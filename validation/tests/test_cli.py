"""The command line contract: report on stdout, plan on disk, honest exit codes."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import PACKAGE_ROOT, baseline, raw_seed, seed_path

PACKAGE_DIR = PACKAGE_ROOT


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PACKAGE_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "erp_validation.cli", *args],
        cwd=str(PACKAGE_DIR),
        env=env,
        capture_output=True,
        text=True,
    )


def test_repository_seed_fails_with_a_readable_report():
    completed = run_cli("--seed", str(seed_path()))
    assert completed.returncode == 1
    assert "SHIBL FACTORY SEED VALIDATION" in completed.stdout
    assert "VERDICT: FAIL" in completed.stdout
    assert "RESULT: FAIL" in completed.stdout
    assert "REF-003" in completed.stdout
    assert "QC-002" in completed.stdout


def test_repaired_seed_exits_zero(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(baseline(), indent=2), encoding="utf-8")
    completed = run_cli("--seed", str(path), "--calendar", "double")
    assert completed.returncode == 0
    assert "VERDICT: PASS" in completed.stdout


def test_unreadable_seed_exits_two(tmp_path):
    completed = run_cli("--seed", str(tmp_path / "absent.json"))
    assert completed.returncode == 2
    assert "cannot read seed file" in completed.stderr


def test_malformed_json_exits_two(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    completed = run_cli("--seed", str(path))
    assert completed.returncode == 2
    assert "not valid JSON" in completed.stderr


def test_schema_violation_exits_two_and_names_the_field(tmp_path):
    data = raw_seed()
    data["bom"]["quantity"] = "one thousand"
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    completed = run_cli("--seed", str(path))
    assert completed.returncode == 2
    assert "bom.quantity" in completed.stderr


def test_plan_file_is_written_and_blocked_steps_are_marked(tmp_path):
    plan_path = tmp_path / "plan.json"
    completed = run_cli("--seed", str(seed_path()), "--plan-out", str(plan_path))
    assert completed.returncode == 1
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["mode"].startswith("OFFLINE DRY RUN")
    assert plan["ok"] is False
    steps = {step["reference"]: step for step in plan["steps"]}
    assert steps["RT-POUCH-01"]["status"] == "blocked"
    assert steps["RT-POUCH-01"]["blocked_by"] == ["REF-003"]
    assert steps["DN-DEMO-2609-01"]["status"] == "blocked"
    assert "QC-003" in steps["DN-DEMO-2609-01"]["blocked_by"]
    assert steps["DN-DEMO-2609-01"]["payload"]["items"][0]["qty"] == 12000
    assert steps["RT-POUCH-01"]["payload"]["operations"][0]["workstation"] == "PRN-01"


def test_json_result_carries_every_rule(tmp_path):
    json_path = tmp_path / "result.json"
    run_cli("--seed", str(seed_path()), "--json-out", str(json_path))
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["exit_code"] == 1
    assert len(payload["rules"]) == 33
    statuses = {rule["rule"]: rule["status"] for rule in payload["rules"]}
    assert statuses["REF-003"] == "FAIL"
    assert statuses["QTY-003"] == "PASS"
    assert payload["capacity"]["route_minutes"] == 1128.0
    assert payload["shortage"][0]["status"] == "UNKNOWN"
    assert any("single shift" in note for note in payload["assumptions"])


def test_report_file_matches_stdout(tmp_path):
    report_path = tmp_path / "report.txt"
    completed = run_cli("--seed", str(seed_path()), "--report", str(report_path))
    assert report_path.read_text(encoding="utf-8").strip() == completed.stdout.strip()


def test_list_rules_prints_every_rule():
    completed = run_cli("--list-rules")
    assert completed.returncode == 0
    assert completed.stdout.count("\n") >= 33
    assert "QC-003" in completed.stdout


def test_strict_mode_fails_on_warnings(tmp_path):
    data = baseline()
    data["commercial_flow"]["quotation"]["customer"] = None
    del data["commercial_flow"]["quotation"]["customer"]
    path = tmp_path / "warn.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    lenient = run_cli("--seed", str(path), "--calendar", "double")
    strict = run_cli("--seed", str(path), "--calendar", "double", "--strict")
    assert lenient.returncode == 0
    assert strict.returncode == 1
    assert "strict mode" in strict.stdout


def test_quiet_success_prints_nothing(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(baseline(), indent=2), encoding="utf-8")
    completed = run_cli("--seed", str(path), "--calendar", "double", "--quiet")
    assert completed.returncode == 0
    assert completed.stdout.strip() == ""
