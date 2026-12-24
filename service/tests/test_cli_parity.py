"""The API and the CLI must agree, byte for byte, on the same seed."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT, SEED


def test_api_validation_equals_cli_output(client, tmp_path: Path):
    output = tmp_path / "cli-result.json"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "erp_validation.cli",
            "--seed",
            str(SEED.resolve()),
            "--json-out",
            str(output),
        ],
        cwd=str(REPO_ROOT / "validation"),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "validation")},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    cli_payload = json.loads(output.read_text(encoding="utf-8"))
    api_payload = client.get("/validation").json()
    assert api_payload == cli_payload


def test_cli_and_api_agree_on_the_plan(client, tmp_path: Path):
    output = tmp_path / "cli-plan.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "erp_validation.cli",
            "--seed",
            str(SEED.resolve()),
            "--plan-out",
            str(output),
        ],
        cwd=str(REPO_ROOT / "validation"),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "validation")},
        capture_output=True,
        text=True,
        check=True,
    )
    cli_plan = json.loads(output.read_text(encoding="utf-8"))
    api_plan = client.get("/import-plan").json()
    assert [(step["reference"], step["status"]) for step in api_plan["steps"]] == [
        (step["reference"], step["status"]) for step in cli_plan["steps"]
    ]
    assert api_plan["ok"] == cli_plan["ok"] is True
