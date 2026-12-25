"""Command line entry point: validate a seed, print a report, emit a plan."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Optional, Sequence

from .benchmark import render_benchmark, render_benchmark_markdown, run_benchmark
from .calendar import ShiftCalendar
from .context import Config
from .engine import LoadError, load_seed, run_rules
from .erpnext_import import (
    ERPNextClient,
    ERPNextConfig,
    ImportConfigError,
    ImportRefused,
    import_seed,
    plan_import,
    render_import_plan,
    render_import_report,
    render_refusal,
    validate_for_import,
)
from .forecasting import ForecastParams, forecast_report, render_forecast
from .numbers import round_numbers
from .report import render
from .rules import RULES
from .simulation import SimulationParams, render_simulation, simulate

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_SEED = PACKAGE_ROOT / "fixtures" / "factory_seed.json"


def default_seed() -> Path:
    """Prefer the repository fixture, fall back to the copy shipped with the engine."""
    candidates = (
        Path("demo") / "factory_seed.json",
        PACKAGE_ROOT.parent / "demo" / "factory_seed.json",
        PACKAGE_SEED,
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return PACKAGE_SEED


def write_output(path: Path, text: str) -> bool:
    """Write an output file, failing cleanly instead of tracebacking.

    An unwritable or nonexistent output path is a usage error like a bad
    numeric flag: one FAIL line on stderr, exit code 2 at the call site.
    """
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: cannot write output file {path}: {exc}", file=sys.stderr)
        return False
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="erp-validate",
        description="Validate the synthetic Shibl factory seed and print a dry-run import plan.",
    )
    parser.add_argument("--seed", type=Path, default=None, help=f"seed file to validate (default: {default_seed()})")
    parser.add_argument("--report", type=Path, default=None, help="also write the readable report to this file")
    parser.add_argument("--json-out", type=Path, default=None, help="write the full machine-readable result here")
    parser.add_argument("--plan-out", type=Path, default=None, help="write the JSON import plan here")
    parser.add_argument(
        "--calendar",
        choices=("single", "double", "continuous"),
        default="single",
        help="shift calendar used for capacity checks (default: single)",
    )
    parser.add_argument("--shifts", type=int, default=None, help="shifts per day (1-4), overrides the calendar preset")
    parser.add_argument("--hours-per-shift", type=float, default=None, help="hours in one shift, in (0, 24] (default 8)")
    parser.add_argument("--efficiency", type=float, default=None, help="fraction of shift time that is productive (0-1]")
    parser.add_argument("--scrap", type=float, default=None, help="scrap fraction in [0, 1) to add to the BOM requirement, e.g. 0.03")
    parser.add_argument("--tolerance", type=float, default=0.0, help="absolute quantity tolerance in [0, 1e12] when comparing documents")
    parser.add_argument(
        "--assume-zero-stock",
        action="store_true",
        help="treat items with no recorded on-hand quantity as having zero stock",
    )
    parser.add_argument(
        "--no-positional-links",
        action="store_true",
        help="fail when a document does not explicitly reference its predecessor instead of inferring the link",
    )
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")
    parser.add_argument(
        "--forecast",
        action="store_true",
        help="print the material demand forecast with its backtest instead of the validation report",
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="run the what-if inventory simulation instead of the validation report",
    )
    parser.add_argument("--days", type=int, default=90, help="simulation horizon in working days, 1-365 (default 90)")
    parser.add_argument(
        "--demand-multiplier", type=float, default=1.0, help="simulation demand multiplier, 0-10 (default 1.0)"
    )
    parser.add_argument(
        "--lead-time-days", type=int, default=5, help="replenishment lead time in days, 0-60 (default 5)"
    )
    parser.add_argument(
        "--forecast-json-out", type=Path, default=None, help="with --forecast, also write the JSON report here"
    )
    parser.add_argument(
        "--simulation-json-out", type=Path, default=None, help="with --simulate, also write the JSON report here"
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="run the fault-injection benchmark (100 corrupted variants) instead of the validation report",
    )
    parser.add_argument(
        "--benchmark-out", type=Path, default=None, help="with --benchmark, write the markdown report here"
    )
    parser.add_argument(
        "--benchmark-json-out", type=Path, default=None, help="with --benchmark, write the JSON results here"
    )
    parser.add_argument(
        "--import-erpnext",
        action="store_true",
        help="validate, then import into ERPNext via REST (ERPNEXT_URL and credentials from the environment); "
        "refuses with zero network calls when validation has errors",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="with --import-erpnext, print exactly what would be created and make no network calls",
    )
    parser.add_argument("--quiet", action="store_true", help="print nothing on success")
    parser.add_argument("--list-rules", action="store_true", help="list every rule and exit")
    return parser


def validate_numeric_args(args: argparse.Namespace) -> None:
    """Bound every numeric flag up front, whichever mode runs.

    A flag that only matters to --simulate/--forecast must still fail
    cleanly when given an absurd value on its own, instead of being
    silently ignored or crashing a later formatting step.
    """
    if not 1 <= args.days <= 365:
        raise ValueError("days must be between 1 and 365")
    if not 0 <= args.lead_time_days <= 60:
        raise ValueError("lead_time_days must be between 0 and 60")
    if not math.isfinite(args.demand_multiplier) or not 0 <= args.demand_multiplier <= 10:
        raise ValueError("demand_multiplier must be a finite number between 0 and 10")


def config_from_args(args: argparse.Namespace) -> Config:
    calendar = ShiftCalendar(
        hours_per_shift=args.hours_per_shift if args.hours_per_shift is not None else 8.0,
        shifts_per_day=args.shifts if args.shifts is not None else {"single": 1, "double": 2, "continuous": 1}[args.calendar],
        working_days=(
            frozenset({0, 1, 2, 3, 4, 5, 6}) if args.calendar == "continuous" else frozenset({0, 1, 2, 3, 4})
        ),
        efficiency=args.efficiency if args.efficiency is not None else 1.0,
        name={"single": "single shift, Mon-Fri", "double": "double shift, Mon-Fri", "continuous": "single shift, seven days"}[
            args.calendar
        ],
    )
    return Config(
        calendar=calendar,
        quantity_tolerance=args.tolerance,
        scrap_percent=args.scrap,
        assume_zero_stock=args.assume_zero_stock,
        allow_positional_links=not args.no_positional_links,
        strict=args.strict,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_rules:
        for rule in RULES:
            print(f"{rule.id:<9} {rule.section:<12} {rule.title}")
        return 0

    seed_path = args.seed or default_seed()
    try:
        validate_numeric_args(args)
        config = config_from_args(args)
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    if args.benchmark:
        try:
            seed_data = json.loads(seed_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"FAIL: cannot read seed file {seed_path}: {exc}", file=sys.stderr)
            return 2
        report = run_benchmark(seed_data, config)
        print(render_benchmark(report))
        if args.benchmark_out:
            if not write_output(args.benchmark_out, render_benchmark_markdown(report)):
                return 2
            print(f"\nMarkdown report written to {args.benchmark_out}")
        if args.benchmark_json_out and not write_output(
            args.benchmark_json_out,
            json.dumps(round_numbers(report), indent=2, ensure_ascii=False),
        ):
            return 2
        return 0

    try:
        seed = load_seed(seed_path)
    except LoadError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        if args.json_out:
            write_output(
                args.json_out,
                json.dumps({"ok": False, "exit_code": 2, "load_error": str(exc)}, indent=2),
            )
        return 2

    if args.import_erpnext:
        try:
            if args.dry_run:
                warnings = validate_for_import(seed, config)
                if warnings:
                    print(f"Validation passed with {len(warnings)} warning(s).")
                print(render_import_plan(plan_import(seed)))
                return 0
            # The gate runs before configuration is read: a refused seed needs
            # no credentials and never reaches the network.
            validate_for_import(seed, config)
            client = ERPNextClient(ERPNextConfig.from_env())
            report = import_seed(seed, client, config=config)
        except ImportRefused as refused:
            print(render_refusal(refused), file=sys.stderr)
            return 1
        except ImportConfigError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 2
        print(render_import_report(report))
        return 0 if report.ok else 1

    if args.forecast:
        try:
            forecast = forecast_report(
                seed, ForecastParams(lead_time_days=args.lead_time_days), config.calendar
            )
        except (ValueError, OverflowError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 2
        print(render_forecast(forecast))
        if args.forecast_json_out and not write_output(
            args.forecast_json_out,
            json.dumps(round_numbers(forecast), indent=2, ensure_ascii=False),
        ):
            return 2
        return 0

    if args.simulate:
        try:
            simulation = simulate(
                seed,
                SimulationParams(
                    days=args.days,
                    demand_multiplier=args.demand_multiplier,
                    lead_time_days=args.lead_time_days,
                ),
                config.calendar,
            )
        except (ValueError, OverflowError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 2
        print(render_simulation(simulation))
        if args.simulation_json_out and not write_output(
            args.simulation_json_out,
            json.dumps(round_numbers(simulation), indent=2, ensure_ascii=False),
        ):
            return 2
        return 0

    result = run_rules(seed, config)
    report = render(result)

    if not args.quiet or not result.ok:
        print(report)

    if args.report and not write_output(args.report, report + "\n"):
        return 2
    if args.json_out and not write_output(
        args.json_out, json.dumps(result.to_dict(), indent=2, ensure_ascii=False)
    ):
        return 2
    if args.plan_out:
        plan = {
            "dataset": result.seed.dataset,
            "source": result.seed.source_path,
            "classification": result.seed.classification,
            "mode": "OFFLINE DRY RUN - no records are created",
            "ok": result.ok,
            "counts": result.findings.counts(),
            "failed_rules": result.findings.rules_failed(),
            "steps": [step.as_dict() for step in result.plan],
        }
        if not write_output(args.plan_out, json.dumps(plan, indent=2, ensure_ascii=False)):
            return 2

    return result.exit_code()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
