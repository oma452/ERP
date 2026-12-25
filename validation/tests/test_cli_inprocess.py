"""The same command line contract, exercised in-process.

`test_cli.py` drives the real `python -m erp_validation.cli` in a subprocess,
which is the contract that matters. A coverage tracer cannot see work done in a
child process, so these tests call `main()` and `render()` directly: they cover
the entry point and the report renderer without pretending the subprocess tests
do.
"""
from __future__ import annotations

import json

from conftest import baseline, seed_path
from erp_validation.cli import build_parser, config_from_args, default_seed, main
from erp_validation.engine import load_seed, run_rules
from erp_validation.report import WIDTH, render
from erp_validation.rules import RULES


def write_seed(tmp_path, data) -> str:
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_main_reports_the_broken_fixture_and_exits_one(capsys):
    assert main(["--seed", str(seed_path())]) == 1
    out = capsys.readouterr().out
    assert "VERDICT: FAIL" in out
    assert "RESULT: FAIL" in out
    assert "REF-003" in out


def test_main_passes_the_repaired_seed_and_exits_zero(tmp_path, capsys):
    assert main(["--seed", write_seed(tmp_path, baseline()), "--calendar", "double"]) == 0
    out = capsys.readouterr().out
    assert "VERDICT: PASS" in out
    assert "RESULT: PASS" in out


def test_main_returns_two_and_records_the_load_error(tmp_path, capsys):
    json_path = tmp_path / "result.json"
    assert main(["--seed", str(tmp_path / "absent.json"), "--json-out", str(json_path)]) == 2
    assert "cannot read seed file" in capsys.readouterr().err
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["exit_code"] == 2


def test_main_writes_report_json_and_plan(tmp_path):
    report_path = tmp_path / "report.txt"
    json_path = tmp_path / "result.json"
    plan_path = tmp_path / "plan.json"
    code = main(
        [
            "--seed",
            str(seed_path()),
            "--report",
            str(report_path),
            "--json-out",
            str(json_path),
            "--plan-out",
            str(plan_path),
        ]
    )
    assert code == 1
    assert report_path.read_text(encoding="utf-8").startswith("=" * WIDTH)
    assert json.loads(json_path.read_text(encoding="utf-8"))["exit_code"] == 1
    assert json.loads(plan_path.read_text(encoding="utf-8"))["mode"].startswith("OFFLINE DRY RUN")


def test_quiet_hides_a_passing_report_but_not_a_failing_one(tmp_path, capsys):
    assert main(["--seed", write_seed(tmp_path, baseline()), "--calendar", "double", "--quiet"]) == 0
    assert capsys.readouterr().out == ""
    assert main(["--seed", str(seed_path()), "--quiet"]) == 1
    assert "VERDICT: FAIL" in capsys.readouterr().out


def test_list_rules_prints_the_catalog_and_exits_zero(capsys):
    assert main(["--list-rules"]) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == len(RULES)
    assert "QC-003" in out


def test_strict_mode_turns_a_warning_into_a_failure(tmp_path, capsys):
    data = baseline()
    del data["commercial_flow"]["quotation"]["customer"]
    path = write_seed(tmp_path, data)
    assert main(["--seed", path, "--calendar", "double"]) == 0
    capsys.readouterr()
    assert main(["--seed", path, "--calendar", "double", "--strict"]) == 1
    assert "strict mode: warnings are treated as failures" in capsys.readouterr().out


def test_every_config_override_reaches_the_config():
    args = build_parser().parse_args(
        [
            "--calendar",
            "continuous",
            "--shifts",
            "2",
            "--hours-per-shift",
            "7.5",
            "--efficiency",
            "0.85",
            "--scrap",
            "0.03",
            "--tolerance",
            "0.5",
            "--assume-zero-stock",
            "--no-positional-links",
            "--strict",
        ]
    )
    config = config_from_args(args)
    assert config.calendar.shifts_per_day == 2
    assert config.calendar.hours_per_shift == 7.5
    assert config.calendar.efficiency == 0.85
    assert config.calendar.working_days == frozenset({0, 1, 2, 3, 4, 5, 6})
    assert config.scrap_percent == 0.03
    assert config.quantity_tolerance == 0.5
    assert config.assume_zero_stock is True
    assert config.allow_positional_links is False
    assert config.strict is True


def test_the_parser_defaults_are_the_documented_ones():
    config = config_from_args(build_parser().parse_args([]))
    assert config.calendar.shifts_per_day == 1
    assert config.calendar.hours_per_shift == 8.0
    assert config.calendar.efficiency == 1.0
    assert config.scrap_percent is None
    assert config.quantity_tolerance == 0.0
    assert config.assume_zero_stock is False
    assert config.allow_positional_links is True
    assert config.strict is False


def test_the_default_seed_exists_on_disk():
    assert default_seed().is_file()


def test_render_handles_a_seed_that_could_not_be_read(tmp_path):
    seed = load_seed(seed_path())
    result = run_rules(seed, config_from_args(build_parser().parse_args([])))
    result.load_error = "cannot read seed file: absent.json"
    text = render(result)
    assert "VERDICT: FAIL - the seed could not be read" in text
    assert "RESULT" not in text
    assert result.exit_code() == 2
    assert result.ok is False


OUTPUT_FLAG_CASES = [
    ([], "--report"),
    ([], "--json-out"),
    ([], "--plan-out"),
    (["--forecast"], "--forecast-json-out"),
    (["--simulate"], "--simulation-json-out"),
    (["--benchmark"], "--benchmark-out"),
    (["--benchmark"], "--benchmark-json-out"),
]


def test_every_output_flag_fails_cleanly_on_an_unwritable_path(tmp_path, capsys):
    seed = write_seed(tmp_path, baseline())
    for mode, flag in OUTPUT_FLAG_CASES:
        bad = tmp_path / "no-such-dir" / "out.txt"
        code = main(["--seed", seed, *mode, flag, str(bad)])
        err = capsys.readouterr().err
        assert code == 2, (flag, code, err)
        assert "FAIL: cannot write output file" in err, flag
        assert "Traceback" not in err, flag


def test_every_output_flag_still_writes_to_a_good_path(tmp_path):
    seed = write_seed(tmp_path, baseline())
    for index, (mode, flag) in enumerate(OUTPUT_FLAG_CASES):
        good = tmp_path / f"out-{index}.txt"
        code = main(["--seed", seed, *mode, flag, str(good)])
        assert code == 0, flag
        assert good.read_text(encoding="utf-8").strip(), flag


def test_load_error_with_unwritable_json_out_still_fails_cleanly(tmp_path, capsys):
    bad = tmp_path / "no-such-dir" / "out.json"
    code = main(["--seed", str(tmp_path / "absent.json"), "--json-out", str(bad)])
    err = capsys.readouterr().err
    assert code == 2
    assert "cannot read seed file" in err
    assert "FAIL: cannot write output file" in err
    assert "Traceback" not in err
