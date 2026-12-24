"""Measure the query layer against the gold set.

    python -m eval.run_eval                 # both splits, human-readable table
    python -m eval.run_eval --split test    # held-out only
    python -m eval.run_eval --json-out eval/last_run.json
    python -m eval.run_eval --fail-under 0.9

Runs against a throwaway SQLite database built from demo/factory_seed.json, so no
server and no network are needed. Latency is measured around the same
``ask()`` call the HTTP endpoint uses.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVICE_ROOT.parent
if str(SERVICE_ROOT) not in sys.path:  # pragma: no cover - import shim for direct use
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import Settings  # noqa: E402
from app.db import Base  # noqa: E402
from app.loader import load_path  # noqa: E402
from app.query.service import ask  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

GOLD = SERVICE_ROOT / "eval" / "gold_set.json"
TOLERANCE = 1e-3


@dataclass
class Outcome:
    id: str
    split: str
    intent: str
    question: str
    correct: bool
    predicted_intent: str
    latency_ms: float
    detail: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "split": self.split,
            "intent": self.intent,
            "question": self.question,
            "correct": self.correct,
            "predicted_intent": self.predicted_intent,
            "latency_ms": round(self.latency_ms, 3),
            "detail": self.detail,
        }


# --------------------------------------------------------------------------
# scoring
# --------------------------------------------------------------------------


def _equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(float(expected) - float(actual)) <= TOLERANCE
    return expected == actual


def _row_matches(expected: Dict[str, Any], actual: Dict[str, Any]) -> bool:
    return all(column in actual and _equal(value, actual[column]) for column, value in expected.items())


def rows_match(expected_rows: Sequence[Dict[str, Any]], actual_rows: Sequence[Dict[str, Any]]) -> bool:
    """Same number of rows, and every expected row finds its own match in any order."""
    if len(expected_rows) != len(actual_rows):
        return False
    unused = list(actual_rows)
    for expected in expected_rows:
        for index, candidate in enumerate(unused):
            if _row_matches(expected, candidate):
                unused.pop(index)
                break
        else:
            return False
    return not unused


def score(expected: Dict[str, Any], answer: Dict[str, Any], intent: Optional[str] = None) -> tuple:
    """(correct, detail).

    ``intent`` is the intent the question is testing. When it is given, an answer
    produced by a different intent is wrong even if the rows happen to match:
    two intents can return the same columns for the same table, and crediting
    that would measure the schema rather than the question.

    A refusal counts only when the layer refused. A refusal that carries an
    execution error is a broken query, not a considered refusal.
    """
    kind = expected.get("kind")
    if kind == "refusal":
        if answer.get("error"):
            return False, f"refused by an execution error: {answer.get('error')}"
        if answer.get("refused"):
            return True, ""
        return False, f"expected a refusal, got intent {answer.get('intent')}"

    if answer.get("refused"):
        return False, f"refused: {answer.get('reason')}"
    if answer.get("error"):
        return False, f"error: {answer.get('error')}"
    if intent is not None and answer.get("intent") != intent:
        return False, f"wrong intent: {answer.get('intent')}"

    block = answer.get("answer") or {}
    if kind == "scalar":
        actual = block.get("value")
        if _equal(expected.get("value"), actual):
            return True, ""
        return False, f"expected {expected.get('value')!r}, got {actual!r}"

    expected_rows = expected.get("rows", [])
    actual_rows = block.get("rows", [])
    if rows_match(expected_rows, actual_rows):
        return True, ""
    return False, f"expected {len(expected_rows)} row(s), got {len(actual_rows)}"


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------


def percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarise(outcomes: Sequence[Outcome]) -> Dict[str, Any]:
    def block(items: Sequence[Outcome]) -> Dict[str, Any]:
        latencies = [item.latency_ms for item in items]
        correct = sum(1 for item in items if item.correct)
        return {
            "n": len(items),
            "correct": correct,
            "accuracy": round(correct / len(items), 4) if items else 0.0,
            "p50_ms": round(percentile(latencies, 0.50), 3),
            "p95_ms": round(percentile(latencies, 0.95), 3),
        }

    by_intent: Dict[str, Dict[str, Any]] = {}
    for outcome in outcomes:
        bucket = by_intent.setdefault(outcome.intent, {"train": [], "test": []})
        bucket.setdefault(outcome.split, []).append(outcome)

    intent_rows = []
    for intent in sorted(by_intent):
        for split in ("train", "test"):
            items = by_intent[intent].get(split, [])
            if items:
                entry = block(items)
                entry.update({"intent": intent, "split": split})
                intent_rows.append(entry)

    return {
        "overall": block(outcomes),
        "train": block([item for item in outcomes if item.split == "train"]),
        "test": block([item for item in outcomes if item.split == "test"]),
        "by_intent": intent_rows,
        "failures": [item.as_dict() for item in outcomes if not item.correct],
    }


# --------------------------------------------------------------------------
# running
# --------------------------------------------------------------------------


def build_session(seed_path: Path, database_url: str = "sqlite://"):
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    load_path(session, seed_path)
    return session


def run(
    gold: Dict[str, Any],
    asker: Callable[[str], Dict[str, Any]],
    split: Optional[str] = None,
) -> List[Outcome]:
    outcomes: List[Outcome] = []
    for entry in gold["questions"]:
        if split and entry["split"] != split:
            continue
        started = time.perf_counter()
        answer = asker(entry["question"])
        elapsed = (time.perf_counter() - started) * 1000.0
        correct, detail = score(entry["expect"], answer, intent=entry.get("intent"))
        outcomes.append(
            Outcome(
                id=entry["id"],
                split=entry["split"],
                intent=entry["intent"],
                question=entry["question"],
                correct=correct,
                predicted_intent=answer.get("intent", ""),
                latency_ms=elapsed,
                detail=detail,
            )
        )
    return outcomes


def render(summary: Dict[str, Any], outcomes: Sequence[Outcome]) -> str:
    lines: List[str] = []
    lines.append("=" * 78)
    lines.append("QUERY LAYER EVALUATION - execution accuracy")
    lines.append("=" * 78)
    lines.append(f"{'split':<10}{'n':>5}{'correct':>9}{'accuracy':>11}{'p50 ms':>10}{'p95 ms':>10}")
    for label in ("train", "test", "overall"):
        block = summary[label]
        lines.append(
            f"{label:<10}{block['n']:>5}{block['correct']:>9}{block['accuracy'] * 100:>10.1f}%"
            f"{block['p50_ms']:>10.1f}{block['p95_ms']:>10.1f}"
        )
    lines.append("")
    lines.append("Per intent")
    lines.append("-" * 78)
    lines.append(f"{'intent':<24}{'split':<8}{'n':>4}{'ok':>5}{'acc':>8}{'p95 ms':>10}")
    for row in summary["by_intent"]:
        lines.append(
            f"{row['intent']:<24}{row['split']:<8}{row['n']:>4}{row['correct']:>5}"
            f"{row['accuracy'] * 100:>7.0f}%{row['p95_ms']:>10.1f}"
        )
    if summary["failures"]:
        lines.append("")
        lines.append(f"Failures ({len(summary['failures'])})")
        lines.append("-" * 78)
        for failure in summary["failures"]:
            lines.append(f"[{failure['id']}/{failure['split']}] {failure['question']}")
            lines.append(
                f"    expected {failure['intent']}, predicted {failure['predicted_intent']}: {failure['detail']}"
            )
    else:
        lines.append("")
        lines.append("Failures: none")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.run_eval", description=__doc__)
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--seed", type=Path, default=REPO_ROOT / "demo" / "factory_seed.json")
    parser.add_argument("--split", choices=("train", "test", "all"), default="all")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--fail-under", type=float, default=None, help="exit 1 if held-out accuracy is below this")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    session = build_session(args.seed)
    settings = Settings(database_url="sqlite://", seed_path=args.seed.resolve(), auto_seed=False)
    asker = lambda question: ask(question, session, settings).as_dict()  # noqa: E731
    outcomes = run(gold, asker, split=None if args.split == "all" else args.split)
    summary = summarise(outcomes)
    summary["gold"] = {
        "version": gold.get("version"),
        "counts": gold.get("counts"),
        "comparison": gold.get("comparison"),
        "method": gold.get("method"),
    }

    if not args.quiet:
        print(render(summary, outcomes))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(summary)
        payload["outcomes"] = [outcome.as_dict() for outcome in outcomes]
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"\nwrote {args.json_out}")

    session.close()
    if args.fail_under is not None:
        target = summary["test"]["accuracy"] if args.split in ("all", "test") else summary["overall"]["accuracy"]
        if target < args.fail_under:
            print(f"held-out accuracy {target:.1%} is below the {args.fail_under:.1%} threshold", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
