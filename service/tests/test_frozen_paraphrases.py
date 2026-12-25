"""The frozen paraphrase set: file shape and harness behaviour.

Deliberately no assertion on the recorded score: pinning it would invite
tuning the planner against the set. The result file is evidence, not a gate.
"""
from __future__ import annotations

import json

from conftest import SERVICE_ROOT
from eval.run_frozen import score_frozen

FROZEN = SERVICE_ROOT / "eval" / "frozen_paraphrases.json"
RESULT = SERVICE_ROOT / "eval" / "frozen_result.json"


def test_frozen_set_and_result_exist_with_matching_questions():
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    result = json.loads(RESULT.read_text(encoding="utf-8"))
    assert len(frozen["questions"]) >= 30
    assert result["n"] == len(frozen["questions"])
    assert [o["id"] for o in result["outcomes"]] == [q["id"] for q in frozen["questions"]]
    assert result["correct"] + len(result["failures"]) == result["n"]


def test_frozen_scoring_counts_intent_and_refusal():
    questions = [
        {"id": "T1", "intent": "stock_on_hand", "question": "q1"},
        {"id": "T2", "intent": "refusal", "question": "q2"},
        {"id": "T3", "intent": "cost", "question": "q3"},
    ]
    answers = {
        "q1": {"intent": "stock_on_hand", "refused": False, "error": None},
        "q2": {"intent": "", "refused": True, "error": None},
        "q3": {"intent": "", "refused": True, "error": None},
    }
    result = score_frozen(questions, lambda q: answers[q])
    assert result["n"] == 3
    assert result["correct"] == 2
    assert [f["id"] for f in result["failures"]] == ["T3"]


DEV = SERVICE_ROOT / "eval" / "dev_paraphrases.json"
DEV_RESULT = SERVICE_ROOT / "eval" / "dev_result.json"
FROZEN_V2 = SERVICE_ROOT / "eval" / "frozen_paraphrases_v2.json"
RESULT_V2 = SERVICE_ROOT / "eval" / "frozen_result_v2.json"
GOLD = SERVICE_ROOT / "eval" / "gold_set.json"


def _normalised(question):
    return " ".join(question.lower().strip(" ?.").split())


def test_frozen_v2_set_and_result_exist_with_matching_questions():
    frozen = json.loads(FROZEN_V2.read_text(encoding="utf-8"))
    result = json.loads(RESULT_V2.read_text(encoding="utf-8"))
    assert len(frozen["questions"]) == 31
    assert sum(1 for q in frozen["questions"] if q["intent"] == "refusal") == 2
    assert result["n"] == len(frozen["questions"])
    assert [o["id"] for o in result["outcomes"]] == [q["id"] for q in frozen["questions"]]
    assert result["correct"] + len(result["failures"]) == result["n"]


def test_dev_set_is_labelled_development_and_not_copied_from_frozen_or_gold():
    dev = json.loads(DEV.read_text(encoding="utf-8"))
    assert dev["kind"] == "development"
    assert "not held-out or frozen evidence" in dev["method"]
    assert len(dev["questions"]) == 40
    dev_questions = {_normalised(q["question"]) for q in dev["questions"]}
    assert len(dev_questions) == 40
    for path in (FROZEN, FROZEN_V2, GOLD):
        other = json.loads(path.read_text(encoding="utf-8"))
        overlap = dev_questions & {_normalised(q["question"]) for q in other["questions"]}
        assert not overlap, (path, overlap)


def test_frozen_v2_wording_differs_from_v1_and_dev():
    v2 = json.loads(FROZEN_V2.read_text(encoding="utf-8"))
    v2_questions = {_normalised(q["question"]) for q in v2["questions"]}
    assert len(v2_questions) == 31
    for path in (FROZEN, DEV):
        other = json.loads(path.read_text(encoding="utf-8"))
        overlap = v2_questions & {_normalised(q["question"]) for q in other["questions"]}
        assert not overlap, (path, overlap)


def test_dev_result_matches_the_dev_set():
    dev = json.loads(DEV.read_text(encoding="utf-8"))
    result = json.loads(DEV_RESULT.read_text(encoding="utf-8"))
    assert result["n"] == len(dev["questions"])
    assert [o["id"] for o in result["outcomes"]] == [q["id"] for q in dev["questions"]]
