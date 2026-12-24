"""The evaluation harness: scoring rules, statistics, and the shipped gold set."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import SERVICE_ROOT
from eval.run_eval import Outcome, percentile, rows_match, run, score, summarise

GOLD = SERVICE_ROOT / "eval" / "gold_set.json"


def answer(rows=None, value=None, kind="rows", refused=False, reason=None, intent="material_requirement"):
    block = {"kind": kind}
    if kind == "rows":
        block["rows"] = rows or []
    else:
        block["value"] = value
    return {"intent": intent, "refused": refused, "reason": reason, "answer": block, "error": None}


def test_rows_match_ignores_order_and_extra_columns():
    expected = [{"item": "A", "required": 1.0}, {"item": "B", "required": 2.0}]
    actual = [{"item": "B", "required": 2.0, "uom": "KG"}, {"item": "A", "required": 1.0, "uom": "KG"}]
    assert rows_match(expected, actual) is True


def test_rows_match_requires_the_same_count():
    assert rows_match([{"item": "A"}], [{"item": "A"}, {"item": "B"}]) is False


def test_rows_match_rejects_a_wrong_value():
    assert rows_match([{"required": 576.0}], [{"required": 575.0}]) is False


def test_rows_match_tolerates_float_noise():
    assert rows_match([{"required": 15.6}], [{"required": 15.600000000000001}]) is True


def test_scalar_scoring():
    ok, _ = score({"kind": "scalar", "value": 12000.0}, answer(value=12000.0, kind="scalar"))
    assert ok is True
    ok, detail = score({"kind": "scalar", "value": 12000.0}, answer(value=11000.0, kind="scalar"))
    assert ok is False and "expected" in detail


def test_refusal_scoring():
    ok, _ = score({"kind": "refusal"}, answer(refused=True, reason="only reads"))
    assert ok is True
    ok, detail = score({"kind": "refusal"}, answer(rows=[{"a": 1}]))
    assert ok is False and "expected a refusal" in detail


def test_a_refusal_never_scores_as_a_row_answer():
    ok, detail = score({"kind": "rows", "rows": [{"item": "A"}]}, answer(refused=True, reason="nope"))
    assert ok is False and "refused" in detail


def test_percentiles():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile(values, 0.5) == 3.0
    assert percentile(values, 0.95) == pytest.approx(4.8)
    assert percentile([], 0.5) == 0.0
    assert percentile([7.0], 0.95) == 7.0


def test_summarise_splits_and_intents():
    outcomes = [
        Outcome("G1", "train", "cost", "q1", True, "cost", 1.0),
        Outcome("G2", "train", "cost", "q2", False, "cost", 3.0),
        Outcome("G3", "test", "cost", "q3", True, "cost", 2.0),
        Outcome("G4", "test", "refusal", "q4", True, "refused", 2.0),
    ]
    summary = summarise(outcomes)
    assert summary["overall"] == {"n": 4, "correct": 3, "accuracy": 0.75, "p50_ms": 2.0, "p95_ms": 2.85}
    assert summary["train"]["accuracy"] == 0.5
    assert summary["test"]["accuracy"] == 1.0
    assert [row["intent"] for row in summary["by_intent"]] == ["cost", "cost", "refusal"]
    assert len(summary["failures"]) == 1


def test_run_with_a_fake_asker():
    gold = {
        "questions": [
            {"id": "T1", "split": "train", "intent": "cost", "question": "worth?", "expect": {"kind": "scalar", "value": 1.0}},
            {"id": "T2", "split": "test", "intent": "cost", "question": "price?", "expect": {"kind": "scalar", "value": 2.0}},
        ]
    }
    def asker(question: str) -> dict:
        return answer(value=1.0 if question == "worth?" else 9.0, kind="scalar", intent="cost")
    outcomes = run(gold, asker)
    assert [outcome.correct for outcome in outcomes] == [True, False]
    assert run(gold, asker, split="test")[0].id == "T2"


# -- the shipped gold set --------------------------------------------------


@pytest.fixture(scope="module")
def gold():
    return json.loads(GOLD.read_text(encoding="utf-8"))


def test_gold_set_is_large_enough_and_split(gold):
    assert len(gold["questions"]) >= 60
    splits = {question["split"] for question in gold["questions"]}
    assert splits == {"train", "test"}
    train = [q for q in gold["questions"] if q["split"] == "train"]
    test = [q for q in gold["questions"] if q["split"] == "test"]
    assert len(train) >= 20 and len(test) >= 20
    assert gold["counts"] == {
        "total": len(gold["questions"]),
        "train": len(train),
        "test": len(test),
        "intents": len({q["intent"] for q in gold["questions"]}),
    }


def test_gold_set_ids_are_unique(gold):
    ids = [question["id"] for question in gold["questions"]]
    assert len(ids) == len(set(ids))


def test_gold_set_covers_every_intent_in_both_splits(gold):
    from app.query.planner import BY_NAME

    intents = {question["intent"] for question in gold["questions"]}
    assert intents - {"refusal"} == set(BY_NAME)
    for intent in intents:
        splits = {q["split"] for q in gold["questions"] if q["intent"] == intent}
        assert splits == {"train", "test"}, f"{intent} is not represented in both splits"


def test_every_expected_answer_is_well_formed(gold):
    for question in gold["questions"]:
        expect = question["expect"]
        assert expect["kind"] in ("rows", "scalar", "refusal"), question["id"]
        if expect["kind"] == "rows":
            assert isinstance(expect["rows"], list) and expect["rows"], question["id"]
            for row in expect["rows"]:
                assert isinstance(row, dict) and row, question["id"]
        if expect["kind"] == "scalar":
            assert isinstance(expect["value"], (int, float)), question["id"]
        assert question["question"].strip(), question["id"]


def test_gold_set_documents_its_method(gold):
    assert gold["method"] and "before the planner" in gold["method"]
    assert "three decimals" in gold["comparison"]
    assert gold["version"]


def test_the_eval_command_runs(tmp_path: Path):
    output = tmp_path / "eval.json"
    completed = subprocess.run(
        [sys.executable, "-m", "eval.run_eval", "--quiet", "--json-out", str(output)],
        cwd=str(SERVICE_ROOT),
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(SERVICE_ROOT), str(SERVICE_ROOT.parent / "validation")])},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["train"]["n"] + payload["test"]["n"] == payload["overall"]["n"]
    assert payload["overall"]["n"] >= 60
    assert 0.0 <= payload["test"]["accuracy"] <= 1.0
    assert payload["overall"]["p95_ms"] > 0


def test_a_wrong_intent_is_not_correct():
    """The reorder-level answer carries the columns the stock question expects."""
    rows = [{"code": "RM-FLM-030", "on_hand": 1400.0, "uom": "KG", "reorder_level": 750.0}]
    answer = {"intent": "reorder_level", "refused": False, "answer": {"kind": "rows", "rows": rows}, "error": None}
    expected = {"kind": "rows", "rows": [{"code": "RM-FLM-030", "on_hand": 1400.0, "uom": "KG"}]}
    assert score(expected, answer, intent="reorder_level")[0] is True
    assert score(expected, answer, intent="stock_on_hand")[0] is False


def test_a_refusal_caused_by_an_execution_error_is_not_a_refusal():
    broken = {"intent": "material_requirement", "refused": True, "reason": "the query could not be run", "error": "x"}
    assert score({"kind": "refusal"}, broken)[0] is False
