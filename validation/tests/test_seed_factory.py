"""demo/seed_factory.py is a wrapper over the real engine, not a key checker."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

from conftest import corrected_seed_path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "demo" / "seed_factory.py"


def run_script(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=60,
    )


def test_demo_seed_passes_with_real_engine_and_plan():
    result = run_script()
    assert result.returncode == 0, result.stderr
    assert "RESULT: PASS" in result.stdout
    assert "Validation: PASS (0 errors, 0 warnings, 33 rules)" in result.stdout
    assert "Planned ERPNext records (24, in dependency order):" in result.stdout
    assert "Work Order: WO-DEMO-2609-01" in result.stdout


def test_broken_fixture_is_refused_by_the_engine():
    fixture = REPO_ROOT / "validation" / "fixtures" / "factory_seed.json"
    result = run_script(str(fixture))
    assert result.returncode == 1
    assert "Seed failed validation with 5 error(s); not importable." in result.stderr
    assert "Planned ERPNext records" not in result.stdout


def test_non_synthetic_seed_is_refused(tmp_path):
    data = json.loads(corrected_seed_path().read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    data["classification"] = "PRODUCTION"
    path = tmp_path / "prod.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = run_script(str(path))
    assert result.returncode == 1
    assert "not marked synthetic" in result.stderr


def test_missing_seed_file_is_exit_2(tmp_path):
    result = run_script(str(tmp_path / "missing.json"))
    assert result.returncode == 2
    assert "FAIL: cannot read seed" in result.stderr


def test_corrupted_seed_that_old_checker_would_pass_is_caught(tmp_path):
    # Every top-level key present and marked synthetic, so the old
    # key-presence checker accepted this; the engine must not.
    data = json.loads(corrected_seed_path().read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    data["production_flow"]["delivery_note"]["warehouse"] = "FG - XXX"
    path = tmp_path / "corrupt.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = run_script(str(path))
    assert result.returncode == 1
    assert "not importable" in result.stderr
