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
