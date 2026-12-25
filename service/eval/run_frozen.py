"""Run the frozen paraphrase set once and record the intent-level result.

    python -m eval.run_frozen

The questions in frozen_paraphrases.json were written after the planner was
frozen and before any of them was run. The result is written to
frozen_result.json exactly as measured; failures stay failures. Do not tune
the planner against this set and then present the new score as frozen: if the
planner changes for other reasons, re-running is fine, but the recorded first
result is the frozen evidence.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVICE_ROOT.parent
if str(SERVICE_ROOT) not in sys.path:  # pragma: no cover - import shim for direct use
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import Settings  # noqa: E402
from app.query.service import ask  # noqa: E402

from eval.run_eval import build_session  # noqa: E402

FROZEN = SERVICE_ROOT / "eval" / "frozen_paraphrases.json"
RESULT = SERVICE_ROOT / "eval" / "frozen_result.json"


def score_frozen(questions: List[Dict[str, Any]], asker: Callable[[str], Dict[str, Any]]) -> Dict[str, Any]:
    outcomes = []
    for entry in questions:
        answer = asker(entry["question"])
        expected = entry["intent"]
        if expected == "refusal":
            correct = bool(answer.get("refused")) and not answer.get("error")
            predicted = "refused" if answer.get("refused") else str(answer.get("intent", ""))
        else:
            correct = (
                not answer.get("refused")
                and not answer.get("error")
                and answer.get("intent") == expected
            )
            predicted = str(answer.get("intent", ""))
        outcomes.append(
            {
                "id": entry["id"],
                "intent": expected,
                "question": entry["question"],
                "correct": correct,
                "predicted_intent": predicted,
                "refused": bool(answer.get("refused")),
                "error": answer.get("error"),
            }
        )
    correct_count = sum(1 for outcome in outcomes if outcome["correct"])
    return {
        "n": len(outcomes),
        "correct": correct_count,
        "accuracy": round(correct_count / len(outcomes), 4) if outcomes else 0.0,
        "failures": [outcome for outcome in outcomes if not outcome["correct"]],
        "outcomes": outcomes,
    }


def main() -> int:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    session = build_session(REPO_ROOT / "demo" / "factory_seed.json")
    settings = Settings(
        database_url="sqlite://",
        seed_path=(REPO_ROOT / "demo" / "factory_seed.json").resolve(),
        auto_seed=False,
    )
    try:
        result = score_frozen(
            frozen["questions"],
            lambda question: ask(question, session, settings).as_dict(),
        )
    finally:
        session.close()
    payload = {
        "method": frozen["method"],
        "scoring": frozen["scoring"],
        "authored": frozen["authored"],
        **result,
    }
    RESULT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"frozen paraphrases: {result['correct']}/{result['n']} correct intent")
    for failure in result["failures"]:
        print(
            f"  FAIL {failure['id']} expected {failure['intent']}, "
            f"predicted {failure['predicted_intent']}: {failure['question']}"
        )
    print(f"wrote {RESULT}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
