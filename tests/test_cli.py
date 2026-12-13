from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

from stormsim import __version__
from stormsim.cli import main, parse_seeds
from stormsim.report import format_table, plural

SMALL = ["--size", "small"]


def run_cli(capsys, *argv):
    assert main(list(argv)) == 0
    return capsys.readouterr().out


def test_parse_seeds():
    assert parse_seeds("1-5") == [1, 2, 3, 4, 5]
    assert parse_seeds("3,7, 11") == [3, 7, 11]
    assert parse_seeds("1-3,10") == [1, 2, 3, 10]
    with pytest.raises(argparse.ArgumentTypeError):
        parse_seeds("5-1")
    with pytest.raises(argparse.ArgumentTypeError):
        parse_seeds(" , ")


def test_run_table_output(capsys):
    out = run_cli(capsys, "run", "--seed", "4", "--severity", "extreme", *SMALL)
    assert "strategy: weighted" in out
    assert "SAIDI" in out and "CAIDI" in out and "Customer-hours interrupted" in out
    assert "Critical facilities" in out and "Restoration curve" in out


def test_run_json_output_is_valid_and_reproducible(capsys):
    args = ["run", "--seed", "4", "--strategy", "nearest", "--storm", "ice", "--json", *SMALL]
    first = json.loads(run_cli(capsys, *args))
    second = json.loads(run_cli(capsys, *args))
    assert first == second
    assert first["result"]["strategy"] == "nearest"
    assert first["storm"]["type"] == "ice"
    assert first["result"]["metrics"]["total_customers"] == first["grid"]["customers"]


def test_compare_table_lists_every_strategy(capsys):
    out = run_cli(capsys, "compare", "--seeds", "1-2", *SMALL)
    for name in ["nearest", "largest-outage", "critical-first", "backbone-first", "weighted"]:
        assert name in out
    assert "Means over 2 seeds" in out


def test_compare_json_subset(capsys):
    data = json.loads(run_cli(capsys, "compare", "--seeds", "1,3", "--strategies", "nearest,weighted",
                              "--json", *SMALL))
    assert data["seeds"] == [1, 3]
    assert {s["strategy"] for s in data["strategies"]} == {"nearest", "weighted"}
    assert all(s["runs"] == 2 for s in data["strategies"])


def test_compare_unknown_strategy_is_an_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["compare", "--strategies", "nearest,bogus", *SMALL])
    assert exc.value.code == 2
    assert "bogus" in capsys.readouterr().err


def test_bad_severity_is_an_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["run", "--severity", "apocalyptic"])
    assert exc.value.code == 2


def test_zero_tree_crews_reports_incomplete_restoration(capsys):
    data = json.loads(run_cli(capsys, "run", "--seed", "4", "--severity", "extreme", "--tree-crews", "0",
                              "--json", *SMALL))
    assert data["storm"]["faults_by_type"]["tree_on_line"] > 0
    assert data["result"]["complete"] is False
    assert data["result"]["metrics"]["etr_hours"] is None
    assert data["result"]["unworkable_faults"]


def test_no_damage_run(capsys):
    out = run_cli(capsys, "run", "--severity", "0", *SMALL)
    assert "0 faults" in out and "nobody lost power" in out


def test_grid_overrides(capsys):
    data = json.loads(run_cli(capsys, "run", "--substations", "3", "--feeders", "1", "--json", *SMALL))
    assert data["grid"]["substations"] == 3 and data["grid"]["feeders"] == 3


def test_strategies_command(capsys):
    out = run_cli(capsys, "strategies")
    assert "weighted" in out and "backbone-first" in out


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out


def test_module_entry_point():
    proc = subprocess.run([sys.executable, "-m", "stormsim", "strategies"], capture_output=True, text=True)
    assert proc.returncode == 0 and "nearest" in proc.stdout


def test_format_helpers():
    table = format_table(["Name", "N"], [["a", "1"], ["bbb", "22"]])
    assert table.splitlines() == ["Name   N", "----  --", "a      1", "bbb   22"]
    assert plural(1, "feeder") == "1 feeder" and plural(2, "feeder") == "2 feeders"


@pytest.mark.parametrize("option", ["--speed-kmh", "--horizon"])
@pytest.mark.parametrize("value", ["nan", "inf", "0", "-5"])
def test_non_finite_or_non_positive_floats_are_errors(capsys, option, value):
    with pytest.raises(SystemExit) as exc:
        main(["run", option, value, *SMALL])
    assert exc.value.code == 2
    assert "finite number > 0" in capsys.readouterr().err


def test_sample_benchmark_matches_live_output(capsys):
    # docs/sample-benchmark.txt (also quoted in the README) must stay byte-for-byte what the
    # CLI prints. Run in CI on Python 3.10-3.13, this also catches any change in the seeded
    # random streams between Python versions.
    path = Path(__file__).resolve().parent.parent / "docs" / "sample-benchmark.txt"
    command, expected = path.read_text().split("\n", 1)
    assert command == "$ stormsim compare --seeds 1-5 --storm wind --severity severe"
    out = run_cli(capsys, *command.split()[2:])
    assert out == expected
