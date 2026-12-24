"""Engine level behaviour: rule registry, plan dependencies, no silent passes."""
from __future__ import annotations

import copy

from conftest import run, seed_path
from erp_validation.calendar import double_shift
from erp_validation.context import Config
from erp_validation.engine import load_seed, run_rules
from erp_validation.rules import RULES, SECTIONS


def test_rule_registry_is_complete_and_unique():
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))
    assert set(SECTIONS) == {rule.section for rule in RULES}
    assert {rule.id.split("-")[0] for rule in RULES} == {"SEED", "REF", "QTY", "UOM", "CAP", "QC", "DATE", "COST"}


def test_the_original_seed_fails_the_rules_it_should(raw_data, tmp_path):
    from erp_validation.calendar import single_shift

    result = run(raw_data, Config(calendar=single_shift()), tmp_path)
    failing = {finding.rule for finding in result.findings.errors}
    assert {"REF-003", "QC-002", "QC-003"} <= failing
    # the two-day window is 960 min per station and no station is asked for more
    assert "CAP-003" not in failing


def test_original_seed_open_defects_are_pinned(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    assert result.findings.counts() == {"total": 30, "errors": 5, "warnings": 16, "infos": 9}
    assert result.findings.rules_failed() == ["QC-002", "QC-003", "REF-003"]


def test_plan_orders_master_data_before_documents(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    sequences = [step.sequence for step in result.plan]
    assert sequences == sorted(sequences)
    keys = [step.key for step in result.plan]
    assert keys.index("company") < keys.index("bom") < keys.index("work_order") < keys.index("delivery_note")


def test_a_blocked_dependency_blocks_the_documents_that_need_it(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    del data["workstations"][1]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    steps = {step.key: step for step in result.plan}
    assert steps["routing"].status == "blocked"
    assert steps["work_order"].status == "blocked"
    assert "REF-003" in steps["work_order"].blocked_by
    assert steps["customer"].status == "ready"


def test_clean_seed_produces_a_fully_ready_plan(baseline_data, tmp_path):
    result = run(baseline_data, Config(calendar=double_shift()), tmp_path)
    assert result.plan_status() == {"ready": len(result.plan), "blocked": 0, "warning": 0}


def test_a_broken_rule_is_reported_instead_of_crashing(raw_data, tmp_path, monkeypatch):
    import erp_validation.rules as rules_module

    broken = rules_module.Rule(id="TEST-999", title="a rule that raises", section="seed", check=lambda ctx, f: 1 / 0)
    result = run_rules(load_seed(seed_path()), Config(), rules=[broken])
    assert result.findings.errors
    assert "ZeroDivisionError" in result.findings.errors[0].message


def test_load_seed_rejects_a_seed_that_is_not_an_object(tmp_path):
    import json

    from erp_validation.engine import LoadError

    path = tmp_path / "list.json"
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    try:
        load_seed(path)
    except LoadError as exc:
        assert "expected an object" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a list seed should not load")
