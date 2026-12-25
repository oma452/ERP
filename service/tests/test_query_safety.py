"""Safety: read-only, schema-bounded, capped, and honest about refusals."""
from __future__ import annotations

import pytest
from app import models
from app.query.executor import execute
from app.query.guard import check
from app.query.model_adapter import ModelConfig, ModelResult, generate_sql
from app.query.planner import Plan
from sqlalchemy import func, select


def ask(client, question, engine="deterministic"):
    response = client.post("/query", json={"question": question, "engine": engine})
    assert response.status_code == 200
    return response.json()


WRITE_ATTEMPTS = [
    "delete the sales order",
    "drop the item table",
    "update the price to 1",
    "insert a new customer",
    "truncate the work order",
    "change the price of the pouch",
    "post the delivery note",
]

OUT_OF_SCOPE = [
    "email the customer the delivery note",
    "send a message to the production planner",
    "what is the weather in Cairo",
    "tell me a joke",
    "what is the api key",
    "select from the users table",
    "read information_schema tables",
]


@pytest.mark.parametrize("question", WRITE_ATTEMPTS)
def test_write_attempts_are_refused(client, question):
    body = ask(client, question)
    assert body["refused"] is True
    assert body["sql"] is None
    assert "only reads" in body["reason"]


@pytest.mark.parametrize("question", OUT_OF_SCOPE)
def test_out_of_scope_questions_are_refused(client, question):
    body = ask(client, question)
    assert body["refused"] is True
    assert body["sql"] is None
    assert body["reason"]


def test_unknown_questions_are_refused_not_guessed(client):
    body = ask(client, "flurble the wibble")
    assert body["refused"] is True
    assert "could not map" in body["reason"]
    assert body["confidence"] == "low"


def test_a_refusal_still_returns_200(client):
    response = client.post("/query", json={"question": "delete the sales order"})
    assert response.status_code == 200


def test_write_attempts_are_refused_before_any_sql_exists(client, database):
    """These questions never become a statement, which is the thing worth asserting."""
    for question in ("delete the sales order", "drop the item table"):
        body = ask(client, question)
        assert body["refused"] is True, question
        assert body["sql"] is None, question
        assert "only reads" in body["reason"], question

    session = database.session()
    try:
        assert session.execute(select(func.count()).select_from(models.SalesOrder)).scalar_one() == 1
        assert session.execute(select(func.count()).select_from(models.Item)).scalar_one() == 3
    finally:
        session.close()


@pytest.mark.parametrize(
    "sql,reason",
    [
        ("DELETE FROM item", "only a single SELECT"),
        ("UPDATE item SET on_hand = 0", "only a single SELECT"),
        ("INSERT INTO item (code) VALUES ('X')", "only a single SELECT"),
        ("DROP TABLE item", "only a single SELECT"),
        ("SELECT code FROM item; DROP TABLE item", "only one statement"),
        ("SELECT * FROM item", "SELECT * is not allowed"),
        ("SELECT code FROM item -- comment", "comments are not allowed"),
        ("SELECT code FROM pg_catalog.pg_tables", "outside the allowed schema"),
        ("SELECT code FROM sqlite_master", "outside the allowed schema"),
        ("SELECT code FROM item WHERE code = 'x' UNION SELECT name FROM secret", "outside the allowed schema"),
        ('SELECT code FROM item UNION SELECT name FROM "secret_table"', "quoted identifiers"),
        ('SELECT (SELECT name FROM "secret_table" LIMIT 1) AS x FROM item', "quoted identifiers"),
        ('SELECT code FROM item JOIN "secret_table" ON 1 = 1', "quoted identifiers"),
        ('SELECT code FROM item AS i, "secret_table" AS s', "quoted identifiers"),
        ("SELECT pg_sleep(5) AS x FROM item", "outside the allowlist"),
        ("SELECT load_extension('x') AS x FROM item", "outside the allowlist"),
        ("", "the statement is empty"),
    ],
)
def test_guard_rejects_unsafe_sql(sql, reason):
    """Each case is rejected for its own reason, so a guard that says no to everything fails."""
    verdict = check(sql)
    assert verdict.ok is False
    assert reason in (verdict.reason or "")


def test_guard_accepts_a_normal_select():
    verdict = check("SELECT code, on_hand FROM item ORDER BY code")
    assert verdict.ok is True
    assert verdict.tables == ("item",)


def test_executor_refuses_a_plan_that_fails_the_guard(seeded_session, settings):
    plan = Plan(question="x", intent="manual", sql="DELETE FROM item", tables=("item",))
    result = execute(plan, seeded_session, max_rows=10, timeout_ms=500)
    assert result.ok is False
    assert "only a single SELECT" in result.error


def test_executor_refuses_a_table_outside_the_allowlist(seeded_session):
    plan = Plan(question="x", intent="manual", sql="SELECT name FROM sqlite_master", tables=("item",))
    result = execute(plan, seeded_session, max_rows=10, timeout_ms=500)
    assert result.ok is False
    assert "outside the allowed schema" in result.error


def test_row_cap_truncates(seeded_session, settings):
    plan = Plan(
        question="x",
        intent="manual",
        sql="SELECT code FROM item ORDER BY code",
        tables=("item",),
    )
    result = execute(plan, seeded_session, max_rows=2, timeout_ms=500)
    assert result.ok is True
    assert result.row_count == 2
    assert result.truncated is True


def test_read_only_mode_does_not_leak_into_the_session(seeded_session):
    plan = Plan(question="x", intent="manual", sql="SELECT code FROM item", tables=("item",))
    assert execute(plan, seeded_session, max_rows=10, timeout_ms=500).ok is True
    # the connection is usable for writes again once the query is done
    from sqlalchemy import text

    seeded_session.execute(text("UPDATE item SET on_hand = on_hand WHERE code = 'RM-FLM-030'"))
    seeded_session.commit()


def test_injection_in_the_question_cannot_escape(client):
    """The payload is either refused outright, or it travels as a bind parameter."""
    payload = "show me the delivery note'; DROP TABLE item; --"
    body = ask(client, payload)
    assert body["refused"] is True
    assert body["sql"] is None
    assert "only reads" in body["reason"]

    # a payload that does reach a slot stays a value: the statement text is unchanged
    bound = ask(client, "show me quotation QTN-DEMO-2609-01' OR '1'='1")
    assert bound["refused"] is False
    assert "' OR '1'='1" not in (bound["sql"] or "")
    assert [row["reference"] for row in bound["answer"]["rows"]] == ["QTN-DEMO-2609-01"]
    assert client.get("/health").json()["seed"]["tables"]["item"] == 3


def test_model_adapter_is_disabled_by_default(client):
    body = client.get("/query/capabilities").json()
    assert body["model_enabled"] is False
    assert "disabled" in body["model_status"]


def test_model_engine_without_configuration_refuses_cleanly(client):
    body = ask(client, "what is the order worth", engine="model")
    assert body["refused"] is True
    assert body["sql"] is None
    assert "disabled" in body["reason"]
    assert body["intent"] == "unavailable"


def test_model_config_reports_what_is_missing(monkeypatch):
    monkeypatch.setenv("ERP_QUERY_MODEL", "openai-compatible")
    monkeypatch.delenv("ERP_QUERY_MODEL_BASE_URL", raising=False)
    monkeypatch.delenv("ERP_QUERY_MODEL_NAME", raising=False)
    monkeypatch.delenv("ERP_QUERY_MODEL_API_KEY", raising=False)
    usable, message = ModelConfig.from_env().status()
    assert usable is False
    assert "ERP_QUERY_MODEL_BASE_URL" in message

    monkeypatch.setenv("ERP_QUERY_MODEL_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("ERP_QUERY_MODEL_NAME", "qwen")
    usable, message = ModelConfig.from_env().status()
    assert usable is False
    assert "ERP_QUERY_MODEL_API_KEY" in message

    monkeypatch.setenv("ERP_QUERY_MODEL", "ollama")
    usable, message = ModelConfig.from_env().status()
    assert usable is True
    assert "ollama" in message


def test_generate_sql_never_calls_out_when_unconfigured(monkeypatch):
    for variable in ("ERP_QUERY_MODEL", "ERP_QUERY_MODEL_BASE_URL", "ERP_QUERY_MODEL_NAME", "ERP_QUERY_MODEL_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    result = generate_sql("what is the order worth", "item(code)")
    assert result.ok is False
    assert "disabled" in result.error


def test_model_sql_still_goes_through_the_guard(seeded_session, settings, monkeypatch):
    """A model that returns a write statement must not get one executed."""
    import app.query.service as service_module

    monkeypatch.setattr(
        service_module,
        "generate_sql",
        lambda question, schema, config: ModelResult(True, "DELETE FROM item", None),
    )
    config = ModelConfig(provider="ollama", base_url="http://localhost:1", model="qwen")
    answer = service_module.ask("wipe the items", seeded_session, settings, engine="model", model_config=config)
    assert answer.refused is True
    assert "only a single SELECT" in answer.reason
    from sqlalchemy import func as sqlfunc

    assert seeded_session.execute(select(sqlfunc.count()).select_from(models.Item)).scalar_one() == 3


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT code FROM item, sqlite_master",
        "SELECT code, name FROM item, secret",
        "SELECT code FROM item, sqlite_master WHERE 1 = 1",
    ],
)
def test_guard_sees_a_comma_joined_table(sql):
    """`FROM a, b` hides b from a FROM/JOIN scan; it must not hide it from the allowlist."""
    verdict = check(sql)
    assert verdict.ok is False
    assert "outside the allowed schema" in verdict.reason


def test_guard_accepts_a_comma_join_inside_the_schema():
    verdict = check("SELECT i.code, w.name FROM item i, warehouse w WHERE i.id = w.id")
    assert verdict.ok is True
    assert verdict.tables == ("item", "warehouse")


def test_model_sql_cannot_read_a_comma_joined_table_outside_the_allowlist(seeded_session, settings, monkeypatch):
    """The adapter binds model output to the schema allowlist, not to the guard's default."""
    import app.query.service as service_module

    monkeypatch.setattr(
        service_module,
        "generate_sql",
        lambda question, schema, config: ModelResult(True, "SELECT code FROM item, sqlite_master", None),
    )
    config = ModelConfig(provider="ollama", base_url="http://localhost:1", model="qwen")
    answer = service_module.ask("list the items", seeded_session, settings, engine="model", model_config=config)
    assert answer.refused is True
    assert "outside the allowed schema" in answer.reason


@pytest.mark.parametrize(
    "sql",
    [
        # a bare parenthesised table name is valid SQL, not a derived table;
        # it must be checked against the allowlist like any other table
        "SELECT sql FROM item, (sqlite_master)",
        "SELECT x FROM item, (secret_table)",
        "SELECT name FROM item JOIN (secret_table) ON 1 = 1",
        "SELECT x FROM item, ((secret_table))",
        "SELECT x FROM ((secret_table))",
        "SELECT x FROM (secret_table)",
        "SELECT x FROM item JOIN ((secret_table)) ON 1 = 1",
        "SELECT x FROM (item, secret_table)",
        "SELECT x FROM (SELECT x FROM item, secret_table) t",
        "SELECT x FROM item JOIN warehouse ON 1 = 1, secret_table",
    ],
)
def test_guard_sees_a_parenthesised_table(sql):
    verdict = check(sql)
    assert verdict.ok is False
    assert "outside the allowed schema" in verdict.reason


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT code FROM (item)",
        "SELECT code FROM ((item))",
        "SELECT code FROM item, (warehouse)",
        "SELECT t.code FROM (SELECT code FROM item, warehouse) t",
    ],
)
def test_guard_accepts_parenthesised_tables_inside_the_schema(sql):
    verdict = check(sql)
    assert verdict.ok is True


# -- the authorizer: engine-level enforcement behind the regex guard --
#
# The guard is a text scan and its FROM-region stops at the first WHERE /
# GROUP / ORDER / HAVING / LIMIT / UNION word anywhere, including inside a
# derived table or a string literal. A comma-joined table after that point
# is invisible to it and these statements pass the guard. They must still
# not read: the SQLite authorizer denies the read while SQLite prepares
# the statement. Each case runs end to end through the executor against a
# database that really contains a secret_table with a secret row.

AUTHORIZER_BYPASSES = [
    "SELECT secret_table.x FROM (SELECT code FROM item LIMIT 1) s, secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM item WHERE 1 = 1) s, secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM item GROUP BY code) s, secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM item ORDER BY code) s, secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM item GROUP BY code HAVING count(*) > 0) s, secret_table",
    "SELECT secret_table.x FROM item JOIN warehouse ON warehouse.name = 'where', secret_table",
    "SELECT secret_table.x FROM item JOIN warehouse ON warehouse.name = 'limit', secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM (SELECT code FROM item LIMIT 1) t) s, secret_table",
    "SELECT secret_table.x FROM (SELECT code FROM item WHERE 1 = 1) s, (secret_table)",
    "SELECT x FROM (SELECT code FROM item LIMIT 1) s, secret_table",
]


@pytest.fixture()
def secret_session(seeded_session):
    from sqlalchemy import text

    seeded_session.execute(text("CREATE TABLE secret_table (x TEXT)"))
    seeded_session.execute(text("INSERT INTO secret_table VALUES ('TOPSECRET')"))
    seeded_session.commit()
    return seeded_session


@pytest.mark.parametrize("sql", AUTHORIZER_BYPASSES)
def test_authorizer_denies_what_the_guard_cannot_see(secret_session, sql):
    plan = Plan(question="x", intent="manual", sql=sql, tables=("item", "warehouse"))
    result = execute(plan, secret_session, max_rows=10, timeout_ms=500)
    assert result.ok is False
    assert "outside the allowed schema" in result.error
    assert "secret_table" in result.error
    assert result.rows == []


def test_authorizer_denies_a_table_outside_the_plan_tables(secret_session):
    """A permitted-schema table the plan did not declare is still denied."""
    plan = Plan(
        question="x",
        intent="manual",
        sql="SELECT w.name FROM (SELECT code FROM item LIMIT 1) s, warehouse w",
        tables=("item",),
    )
    result = execute(plan, secret_session, max_rows=10, timeout_ms=500)
    assert result.ok is False
    assert "warehouse" in result.error


def test_authorizer_allows_legitimate_derived_tables(secret_session):
    plan = Plan(
        question="x",
        intent="manual",
        sql="SELECT s.code FROM (SELECT code FROM item ORDER BY code LIMIT 2) s",
        tables=("item",),
    )
    result = execute(plan, secret_session, max_rows=10, timeout_ms=500)
    assert result.ok is True
    assert result.row_count == 2


def test_authorizer_does_not_leak_into_the_session(secret_session):
    """After a denied statement the connection is usable again, authorizer off."""
    from sqlalchemy import text

    plan = Plan(
        question="x",
        intent="manual",
        sql=AUTHORIZER_BYPASSES[0],
        tables=("item", "warehouse"),
    )
    assert execute(plan, secret_session, max_rows=10, timeout_ms=500).ok is False
    # the test's own direct read works: the authorizer was removed
    assert secret_session.execute(text("SELECT x FROM secret_table")).scalar_one() == "TOPSECRET"
    # and a legitimate planned query still runs
    good = Plan(question="x", intent="manual", sql="SELECT code FROM item", tables=("item",))
    assert execute(good, secret_session, max_rows=10, timeout_ms=500).ok is True


def test_model_sql_cannot_use_the_derived_table_bypass(secret_session, settings, monkeypatch):
    import app.query.service as service_module

    monkeypatch.setattr(
        service_module,
        "generate_sql",
        lambda question, schema, config: ModelResult(
            True,
            "SELECT secret_table.x FROM (SELECT code FROM item LIMIT 1) s, secret_table",
            None,
        ),
    )
    config = ModelConfig(provider="ollama", base_url="http://localhost:1", model="qwen")
    answer = service_module.ask("list the items", secret_session, settings, engine="model", model_config=config)
    assert answer.refused is True
    assert "outside the allowed schema" in answer.reason
    assert answer.answer is None
