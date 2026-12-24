"""No response may serialise a binary-float tail.

The check parses the raw response body with ``parse_float=str``, so it sees the
literal digits that went over the wire rather than a float that has already been
re-parsed into something tidier.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Iterator

import pytest
from conftest import REPO_ROOT, SEED

DECIMALS = 3

ENDPOINTS = [
    "/",
    "/health",
    "/documents",
    "/documents/quotation",
    "/documents/sales-order",
    "/documents/material-request",
    "/documents/work-order",
    "/documents/quality-checkpoint",
    "/documents/delivery-note",
    "/validation",
    "/validation/rules",
    "/materials/requirement",
    "/materials/shortage",
    "/capacity",
    "/import-plan",
    "/capacity?calendar=double",
    "/validation?calendar=continuous",
    "/query?question=how much film do we need for the order",
    "/query?question=can we make 12000 pouches in the window",
    "/query?question=delete the sales order",
    "/query/capabilities",
    "/forecast",
]


class RawFloat(str):
    """A float literal exactly as it appeared in the JSON body."""


def literals(node) -> Iterator[str]:
    if isinstance(node, RawFloat):
        yield str(node)
    elif isinstance(node, dict):
        for value in node.values():
            yield from literals(value)
    elif isinstance(node, list):
        for value in node:
            yield from literals(value)


def decimals(literal: str) -> int:
    return max(0, -Decimal(literal).as_tuple().exponent)


@pytest.mark.parametrize("path", ENDPOINTS)
def test_no_float_has_more_than_three_decimals(client, path):
    response = client.get(path)
    assert response.status_code == 200, path
    body = json.loads(response.text, parse_float=RawFloat)
    offenders = [literal for literal in literals(body) if decimals(literal) > DECIMALS]
    assert offenders == [], f"{path} serialises {offenders}"


def test_every_endpoint_was_checked(client):
    """Guard against a new endpoint quietly escaping the formatting check."""
    documented = {path for path in client.get("/openapi.json").json()["paths"]}
    covered = {path.split("?")[0] for path in ENDPOINTS}
    # /simulate is a POST and /dashboard is HTML, so neither fits the GET list
    # above; /simulate has its own formatting check below
    assert documented - covered == {"/documents/{doc_type}", "/simulate", "/dashboard"}


def test_simulate_response_has_no_float_tail(client):
    response = client.post("/simulate", json={"days": 90, "demand_multiplier": 1.3})
    assert response.status_code == 200
    body = json.loads(response.text, parse_float=RawFloat)
    offenders = [literal for literal in literals(body) if decimals(literal) > DECIMALS]
    assert offenders == []


def test_the_ink_requirement_has_no_tail(client):
    body = client.get("/materials/requirement").json()
    ink = next(row for row in body["rows"] if row["item"] == "RM-INK-BLK")
    assert ink["gross"] == 15.6
    assert "15.600000000000001" not in client.get("/materials/requirement").text
    shortage = client.get("/materials/shortage")
    rows = {row["item"]: row for row in shortage.json()["rows"]}
    assert rows["RM-INK-BLK"]["required"] == 15.6
    assert "15.600000000000001" not in shortage.text


def test_error_responses_are_clean_too(client):
    for path in ("/documents/packing-list", "/capacity?calendar=triple"):
        response = client.get(path)
        assert response.status_code in (404, 422)
        assert "000000" not in response.text


def test_the_cli_json_is_clean_as_well(tmp_path: Path):
    output = tmp_path / "cli.json"
    completed = subprocess.run(
        [sys.executable, "-m", "erp_validation.cli", "--seed", str(SEED.resolve()), "--json-out", str(output)],
        cwd=str(REPO_ROOT / "validation"),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "validation")},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    body = json.loads(output.read_text(encoding="utf-8"), parse_float=RawFloat)
    offenders = [literal for literal in literals(body) if decimals(literal) > DECIMALS]
    assert offenders == []
    assert "15.600000000000001" not in output.read_text(encoding="utf-8")


def test_rounding_keeps_the_real_precision():
    from erp_validation.numbers import round_number

    assert round_number(15.600000000000001) == 15.6
    assert round_number(29.400000000000002) == 29.4
    assert round_number(74400.0) == 74400.0
    assert round_number(-0.0001) == 0.0
    assert round_number(2.3456) == 2.346
