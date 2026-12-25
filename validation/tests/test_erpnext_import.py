"""ERPNext import gate: refusal, dry-run, sequence, auth, errors. HTTP is mocked."""
from __future__ import annotations

import copy
import json

import pytest
from conftest import corrected_seed_path
from erp_validation.erpnext_import import (
    ERPNextAPIError,
    ERPNextClient,
    ERPNextConfig,
    ImportConfigError,
    ImportRefused,
    import_seed,
    main,
    plan_import,
    render_import_plan,
    render_import_report,
    render_refusal,
    validate_for_import,
)
from erp_validation.models import Seed


@pytest.fixture()
def seed_data():
    return json.loads(corrected_seed_path().read_text(encoding="utf-8"))


@pytest.fixture()
def seed(seed_data):
    return Seed.parse(copy.deepcopy(seed_data))


def invalid_seed(seed_data):
    data = copy.deepcopy(seed_data)
    data["production_flow"]["delivery_note"]["warehouse"] = "FG - XXX"
    data["production_flow"]["quality_checkpoint"]["outcome"] = "FAIL"
    return Seed.parse(data)


class FakeTransport:
    """Records every call; answers from a script keyed by (method, path fragment)."""

    def __init__(self, existing=(), fail_on=None, login_cookie="sid=abc123; Path=/; HttpOnly"):
        self.calls = []
        self.existing = set(existing)  # (doctype, name) pairs already on the instance
        self.fail_on = fail_on  # (method, fragment, status, body)
        self.login_cookie = login_cookie
        self.created = []

    def __call__(self, method, url, headers, body):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        if self.fail_on and method == self.fail_on[0] and self.fail_on[1] in url:
            return self.fail_on[2], self.fail_on[3], {}
        if url.endswith("/api/method/login"):
            return 200, {"message": "Logged In"}, {"Set-Cookie": self.login_cookie}
        if method == "GET":
            for doctype, name in self.existing:
                if url.endswith(f"/api/resource/{doctype.replace(' ', '%20')}/{name.replace(' ', '%20')}"):
                    return 200, {"data": {"name": name}}, {}
            return 404, {"exc_type": "DoesNotExistError"}, {}
        if method == "POST":
            self.created.append((url, body))
            return 200, {"data": {"name": (body or {}).get("name", "created")}}, {}
        return 405, {"error": "method not allowed"}, {}


def token_config():
    return ERPNextConfig(base_url="https://erp.example.com", api_key="key123", api_secret="secret456")


# -- the gate ---------------------------------------------------------------


def test_invalid_seed_is_refused_with_zero_network_calls(seed_data):
    transport = FakeTransport()
    client = ERPNextClient(token_config(), transport=transport)
    with pytest.raises(ImportRefused) as refused:
        import_seed(invalid_seed(seed_data), client)
    assert transport.calls == []
    assert refused.value.findings
    assert all(finding["explanation"] and finding["suggested_fix"] for finding in refused.value.findings)


def test_refusal_rendering_shows_why_and_fix(seed_data):
    with pytest.raises(ImportRefused) as refused:
        validate_for_import(invalid_seed(seed_data))
    rendered = render_refusal(refused.value)
    assert "REFUSED" in rendered
    assert "Why:" in rendered
    assert "Fix:" in rendered
    assert "no network calls made" in rendered


def test_valid_seed_passes_the_gate(seed):
    assert validate_for_import(seed) == []


def test_dry_run_makes_zero_network_calls(seed):
    transport = FakeTransport()
    client = ERPNextClient(token_config(), transport=transport)
    report = import_seed(seed, client, dry_run=True)
    assert transport.calls == []
    assert report.dry_run is True
    assert report.ok is True
    assert len(report.pending) == len(plan_import(seed))


def test_dry_run_still_refuses_an_invalid_seed(seed_data):
    with pytest.raises(ImportRefused):
        import_seed(invalid_seed(seed_data), dry_run=True)


def test_dry_run_plan_prints_every_payload(seed):
    rendered = render_import_plan(plan_import(seed))
    assert "No network calls were made." in rendered
    for step in plan_import(seed):
        assert step.doctype in rendered
        assert step.name in rendered
    assert '"item_code": "RM-FLM-030"' in rendered


# -- the mapping --------------------------------------------------------------


def test_plan_covers_the_seed_in_dependency_order(seed):
    steps = plan_import(seed)
    doctypes = [step.doctype for step in steps]
    for expected in (
        "Company", "Warehouse", "Workstation", "Item", "Stock Entry", "Operation",
        "Routing", "BOM", "Customer", "Quotation", "Sales Order", "Material Request",
        "Work Order", "Quality Inspection", "Delivery Note",
    ):
        assert expected in doctypes
    assert doctypes.index("Item") < doctypes.index("BOM") < doctypes.index("Work Order")
    assert doctypes.index("Work Order") < doctypes.index("Quality Inspection")
    assert doctypes.index("Quality Inspection") < doctypes.index("Delivery Note")


def test_plan_maps_reorder_levels_and_opening_stock(seed):
    steps = {step.key: step for step in plan_import(seed)}
    film = steps["Item:RM-FLM-030"].payload
    assert film["stock_uom"] == "Kg"
    assert film["reorder_levels"][0]["warehouse_reorder_level"] == 750
    opening = steps["Stock Entry:opening stock RM-FLM-030"]
    assert opening.payload["items"][0]["qty"] == 1400.0
    assert opening.only_if_created == "Item:RM-FLM-030"
    assert opening.check_existing is False


def test_plan_maps_qc_readings_with_limits(seed):
    steps = {step.key: step for step in plan_import(seed)}
    qc = steps["Quality Inspection:QC-DEMO-2609-01"].payload
    assert qc["status"] == "Accepted"
    assert qc["reference_type"] == "Work Order"
    assert len(qc["readings"]) == 3
    assert "limit >= 8" in qc["readings"][0]["specification"]


# -- a successful import -------------------------------------------------------


def test_successful_import_checks_then_creates_everything(seed):
    transport = FakeTransport()
    client = ERPNextClient(token_config(), transport=transport)
    report = import_seed(seed, client)
    assert report.ok is True
    assert report.failed is None
    assert len(report.created) == len(plan_import(seed))
    assert report.existing == []
    posts = [call for call in transport.calls if call["method"] == "POST"]
    gets = [call for call in transport.calls if call["method"] == "GET"]
    assert len(posts) == len(plan_import(seed))
    # every checkable record is existence-checked before it is created
    assert len(gets) == sum(1 for step in plan_import(seed) if step.check_existing)


def test_token_auth_header_is_constructed_from_config(seed):
    transport = FakeTransport()
    client = ERPNextClient(token_config(), transport=transport)
    import_seed(seed, client)
    assert transport.calls
    for call in transport.calls:
        assert call["headers"]["Authorization"] == "token key123:secret456"


def test_existing_records_are_skipped_not_duplicated(seed):
    everything = {(step.doctype, step.name) for step in plan_import(seed) if step.check_existing}
    transport = FakeTransport(existing=everything)
    client = ERPNextClient(token_config(), transport=transport)
    report = import_seed(seed, client)
    assert report.ok is True
    assert report.created == []
    assert len(report.existing) == len(everything)
    # opening stock is skipped too: its item was not newly created
    assert len(report.skipped) == 2
    assert [call for call in transport.calls if call["method"] == "POST"] == []


def test_session_auth_logs_in_once_and_carries_the_cookie(seed):
    config = ERPNextConfig(
        base_url="https://erp.example.com", username="omar@example.com", password="pw"
    )
    transport = FakeTransport()
    client = ERPNextClient(config, transport=transport)
    report = import_seed(seed, client)
    assert report.ok is True
    logins = [call for call in transport.calls if call["url"].endswith("/api/method/login")]
    assert len(logins) == 1
    assert logins[0]["body"] == {"usr": "omar@example.com", "pwd": "pw"}
    resource_calls = [call for call in transport.calls if "/api/resource/" in call["url"]]
    assert resource_calls
    for call in resource_calls:
        assert call["headers"].get("Cookie") == "sid=abc123"
        assert "Authorization" not in call["headers"]


# -- failures -------------------------------------------------------------------


def test_api_error_is_reported_plainly_with_partial_state(seed):
    transport = FakeTransport(
        fail_on=("POST", "/api/resource/BOM", 417, {"exc": "Item group Finished Good does not exist"})
    )
    client = ERPNextClient(token_config(), transport=transport)
    report = import_seed(seed, client)
    assert report.ok is False
    assert report.failed.startswith("BOM:")
    assert "HTTP 417" in report.failure
    assert "Finished Good does not exist" in report.failure
    assert report.created  # earlier records really were created
    assert report.pending  # later records were never attempted
    assert "Work Order:WO-DEMO-2609-01" in report.pending
    rendered = render_import_report(report)
    assert "Partial import" in rendered
    assert "Nothing was rolled back" in rendered


def test_existence_check_error_aborts_instead_of_guessing(seed):
    transport = FakeTransport(fail_on=("GET", "/api/resource/Company", 500, "Internal Server Error"))
    client = ERPNextClient(token_config(), transport=transport)
    report = import_seed(seed, client)
    assert report.ok is False
    assert report.created == []
    assert "HTTP 500" in report.failure


def test_create_raises_api_error_with_status_and_body():
    transport = FakeTransport(fail_on=("POST", "/api/resource/Item", 403, {"exc": "not permitted"}))
    client = ERPNextClient(token_config(), transport=transport)
    with pytest.raises(ERPNextAPIError) as error:
        client.create("Item", {"doctype": "Item", "item_code": "X"})
    assert error.value.status == 403
    assert "not permitted" in str(error.value)


def test_failed_login_is_an_api_error(seed):
    config = ERPNextConfig(base_url="https://erp.example.com", username="u", password="wrong")
    transport = FakeTransport(fail_on=("POST", "/api/method/login", 401, {"message": "Invalid login"}))
    client = ERPNextClient(config, transport=transport)
    report = import_seed(seed, client)
    assert report.ok is False
    assert "HTTP 401" in report.failure


# -- configuration ---------------------------------------------------------------


def test_config_requires_url_and_credentials():
    with pytest.raises(ImportConfigError):
        ERPNextConfig.from_env({})
    with pytest.raises(ImportConfigError):
        ERPNextConfig.from_env({"ERPNEXT_URL": "https://erp.example.com"})
    with pytest.raises(ImportConfigError):
        ERPNextConfig.from_env(
            {"ERPNEXT_URL": "https://erp.example.com", "ERPNEXT_API_KEY": "only-key"}
        )


def test_config_from_env_token_and_session():
    token = ERPNextConfig.from_env(
        {
            "ERPNEXT_URL": "https://erp.example.com/",
            "ERPNEXT_API_KEY": "k",
            "ERPNEXT_API_SECRET": "s",
        }
    )
    assert token.base_url == "https://erp.example.com"
    assert token.auth_mode == "token"
    session = ERPNextConfig.from_env(
        {
            "ERPNEXT_URL": "https://erp.example.com",
            "ERPNEXT_USERNAME": "u",
            "ERPNEXT_PASSWORD": "p",
        }
    )
    assert session.auth_mode == "session"


# -- command line ------------------------------------------------------------------


def test_cli_dry_run_needs_no_credentials(capsys):
    assert main(["--seed", str(corrected_seed_path()), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out
    assert "No network calls were made." in out


def test_cli_refuses_invalid_seed_before_credentials(seed_data, tmp_path, capsys):
    data = copy.deepcopy(seed_data)
    data["production_flow"]["delivery_note"]["warehouse"] = "FG - XXX"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    transport = FakeTransport()
    assert main(["--seed", str(path)], transport=transport) == 1
    assert transport.calls == []
    assert "REFUSED" in capsys.readouterr().err


# -- transport, rendering and CLI branches ---------------------------------------


def test_urllib_transport_parses_json_and_sends_body(monkeypatch):
    import io
    import urllib.request

    from erp_validation import erpnext_import

    seen = {}

    class FakeResponse:
        status = 201
        headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"data": {"name": "X"}}'

    def fake_urlopen(request):
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["headers"] = dict(request.header_items())
        seen["data"] = request.data
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    status, body, headers = erpnext_import.urllib_transport(
        "POST", "https://erp.example.com/api/resource/Item", {"Accept": "application/json"}, {"a": 1}
    )
    assert status == 201
    assert body == {"data": {"name": "X"}}
    assert headers["Content-Type"] == "application/json"
    assert seen["method"] == "POST"
    assert json.loads(seen["data"].decode("utf-8")) == {"a": 1}
    assert seen["headers"]["Content-type"] == "application/json"
    assert io  # silence unused-import style checkers in editors


def test_urllib_transport_returns_http_error_instead_of_raising(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    from erp_validation import erpnext_import

    def raising(request):
        raise urllib.error.HTTPError(
            request.full_url, 417, "Expectation Failed", {"X-Test": "1"}, io.BytesIO(b'{"exc": "nope"}')
        )

    monkeypatch.setattr(urllib.request, "urlopen", raising)
    status, body, headers = erpnext_import.urllib_transport(
        "GET", "https://erp.example.com/api/resource/Item/X", {}, None
    )
    assert status == 417
    assert body == {"exc": "nope"}
    assert headers["X-Test"] == "1"


def test_urllib_transport_non_json_body_passes_through_as_text(monkeypatch):
    import urllib.request

    from erp_validation import erpnext_import

    class FakeResponse:
        status = 200
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"<html>login page</html>"

    monkeypatch.setattr(urllib.request, "urlopen", lambda request: FakeResponse())
    status, body, _headers = erpnext_import.urllib_transport(
        "GET", "https://erp.example.com/api/resource/Item/X", {}, None
    )
    assert status == 200
    assert body == "<html>login page</html>"
    assert erpnext_import._maybe_json("not json") == "not json"
    assert erpnext_import._maybe_json('{"a": 1}') == {"a": 1}


def test_import_seed_without_client_is_a_config_error(seed):
    with pytest.raises(ImportConfigError):
        import_seed(seed, None)


def test_render_report_covers_warnings_dry_run_skipped_and_complete():
    from erp_validation.erpnext_import import ImportReport

    warning = {"rule": "R1", "subject": "Item X", "message": "check this"}
    dry = render_import_report(ImportReport(dry_run=True, warnings=[warning]))
    assert "Validation passed with 1 warning(s):" in dry
    assert "[WARN] R1 Item X: check this" in dry
    assert "Dry run complete; nothing was created." in dry

    done = render_import_report(
        ImportReport(
            dry_run=False,
            created=["Item:X"],
            existing=["Company:Y"],
            skipped=["Stock Entry:Z"],
            warnings=[warning],
        )
    )
    assert "Created 1: Item:X" in done
    assert "Already existed 1: Company:Y" in done
    assert "Skipped 1: Stock Entry:Z" in done
    assert done.endswith("Import complete.")


def test_cli_json_out_writes_dry_run_report(tmp_path):
    out = tmp_path / "report.json"
    assert main(["--seed", str(corrected_seed_path()), "--dry-run", "--json-out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["dry_run"] is True
    assert report["ok"] is True
    assert len(report["pending"]) == 24


def test_cli_missing_seed_file_is_exit_2(tmp_path, capsys):
    assert main(["--seed", str(tmp_path / "missing.json"), "--dry-run"]) == 2
    assert "FAIL:" in capsys.readouterr().err


def test_cli_without_credentials_is_exit_2_after_gate(monkeypatch, capsys):
    for name in (
        "ERPNEXT_URL",
        "ERPNEXT_API_KEY",
        "ERPNEXT_API_SECRET",
        "ERPNEXT_USERNAME",
        "ERPNEXT_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    transport = FakeTransport()
    assert main(["--seed", str(corrected_seed_path())], transport=transport) == 2
    assert transport.calls == []
    assert "FAIL:" in capsys.readouterr().err


def test_cli_real_import_with_mocked_transport(monkeypatch, capsys):
    monkeypatch.setenv("ERPNEXT_URL", "https://erp.example.com")
    monkeypatch.setenv("ERPNEXT_API_KEY", "key123")
    monkeypatch.setenv("ERPNEXT_API_SECRET", "secret456")
    transport = FakeTransport()
    assert main(["--seed", str(corrected_seed_path())], transport=transport) == 0
    assert "Import complete." in capsys.readouterr().out
    assert transport.calls


def test_cli_failed_import_is_exit_1(monkeypatch, capsys):
    monkeypatch.setenv("ERPNEXT_URL", "https://erp.example.com")
    monkeypatch.setenv("ERPNEXT_API_KEY", "key123")
    monkeypatch.setenv("ERPNEXT_API_SECRET", "secret456")
    transport = FakeTransport(fail_on=("POST", "/api/resource/Company", 500, {"exc": "boom"}))
    assert main(["--seed", str(corrected_seed_path())], transport=transport) == 1
    out = capsys.readouterr().out
    assert "FAILED at Company:" in out
    assert "Partial import" in out
