"""``stormsim fieldcalc`` through main()."""

from __future__ import annotations

import json

import pytest

from stormsim import __version__
from stormsim.cli import main
from stormsim.fieldcalc import DISCLAIMER

CASES = {
    "sag": ["sag", "--span", "300", "--weight", "0.5", "--tension", "1000"],
    "sag-inverse": ["sag", "--span", "300", "--weight", "0.5", "--sag", "5.625"],
    "voltage-drop-1": ["voltage-drop", "--current", "50", "--length", "200", "--r", "0.2", "--voltage", "240"],
    "voltage-drop-3": ["voltage-drop", "--phases", "3", "--current", "100", "--length", "300", "--r", "0.1",
                       "--voltage", "480"],
    "fault-current": ["fault-current", "--kva", "500", "--voltage", "480", "--impedance", "5.75"],
    "transformer": ["transformer", "--load-kw", "40", "--pf", "0.9", "--demand-factor", "0.8",
                    "--growth-pct", "25", "--secondary-v", "240", "--primary-v", "7200"],
    "sling": ["sling", "--load", "2000", "--angle", "60", "--wll", "2000"],
    "mad": ["mad", "--kv", "12.47"],
}

# Expected headline values (hand-worked in the per-module tests).
EXPECTED = {
    "sag": 5.625, "sag-inverse": 1000.0, "voltage-drop-1": 4.0, "voltage-drop-3": 5.196,
    "fault-current": 10459.2, "transformer": 50, "sling": 1154.7, "mad": 2.24,
}


def run(capsys, *argv: str) -> str:
    assert main(["fieldcalc", *argv]) == 0
    return capsys.readouterr().out


def first_disclaimer_line() -> str:
    return "SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only."


@pytest.mark.parametrize("case", list(CASES))
def test_text_output_starts_with_disclaimer(capsys, case):
    out = run(capsys, *CASES[case])
    lines = out.splitlines()
    assert set(lines[0]) == {"!"}
    assert first_disclaimer_line() in lines[1]
    assert "Formula:" in out and "Reference:" in out and "Result:" in out


@pytest.mark.parametrize("case", list(CASES))
def test_json_output(capsys, case):
    data = json.loads(run(capsys, *CASES[case], "--json"))
    assert data["disclaimer"] == DISCLAIMER
    assert data["version"] == __version__
    result = data["result"]
    assert set(result) == {"name", "value", "units", "formula", "reference", "inputs", "extra", "warnings"}
    assert result["value"] == pytest.approx(EXPECTED[case], abs=1e-3)


def test_sag_text_shows_hand_arithmetic(capsys):
    out = run(capsys, *CASES["sag"])
    assert "Result: 5.625 ft" in out
    assert "D = w*S^2/(8*H) = 0.5*300^2/(8*1000) = 5.625 ft" in out


def test_voltage_drop_three_phase_flag(capsys):
    data = json.loads(run(capsys, *CASES["voltage-drop-3"], "--json"))
    assert data["result"]["inputs"]["phases"] == 3
    assert "three-phase" in data["result"]["name"]


def test_fault_current_single_phase(capsys):
    data = json.loads(run(capsys, "fault-current", "--kva", "50", "--voltage", "240", "--impedance", "2",
                          "--phases", "1", "--json"))
    assert data["result"]["value"] == pytest.approx(10416.7, abs=0.1)


def test_transformer_three_phase(capsys):
    data = json.loads(run(capsys, "transformer", "--load-kw", "200", "--pf", "0.85", "--phases", "3",
                          "--secondary-v", "480", "--json"))
    assert data["result"]["value"] == 300


def test_sling_json_capacity_flag(capsys):
    data = json.loads(run(capsys, "sling", "--load", "4000", "--angle", "45", "--wll", "2500", "--json"))
    assert data["result"]["extra"]["within_rated_capacity"] is False


def test_mad_text_has_field_use_warning(capsys):
    out = run(capsys, *CASES["mad"])
    assert "NEVER USE THIS FOR LIVE FIELD DECISIONS" in out
    assert "2.24 ft qualified phase-to-phase; 10 ft unqualified" in out


def test_mad_avoid_contact_json_value_is_null(capsys):
    data = json.loads(run(capsys, "mad", "--kv", "0.24", "--json"))
    assert data["result"]["value"] is None


def test_list_text(capsys):
    out = run(capsys, "list")
    assert first_disclaimer_line() in out
    for cmd in ["sag", "voltage-drop", "fault-current", "transformer", "sling", "mad"]:
        assert cmd in out


def test_list_json(capsys):
    data = json.loads(run(capsys, "list", "--json"))
    assert data["disclaimer"] == DISCLAIMER
    assert [c["command"] for c in data["calculations"]] == [
        "sag", "voltage-drop", "fault-current", "transformer", "sling", "mad",
    ]


@pytest.mark.parametrize("argv, message", [
    (["sag", "--span", "0", "--weight", "0.5", "--tension", "1000"], "span_ft must be greater than 0"),
    (["sag", "--span", "300", "--weight", "0.5", "--tension", "nan"], "finite"),
    (["sag", "--span", "300", "--weight", "-1", "--sag", "5"], "weight_lb_per_ft"),
    (["sling", "--load", "1000", "--angle", "25"], "30-degree minimum"),
    (["sling", "--load", "1000", "--angle", "95"], "cannot exceed 90"),
    (["mad", "--kv", "115"], "72.5"),
    (["mad", "--kv", "inf"], "finite"),
    (["voltage-drop", "--current", "50", "--length", "200", "--r", "0.2", "--voltage", "240", "--pf", "1.5"],
     "power_factor"),
    (["fault-current", "--kva", "500", "--voltage", "480", "--impedance", "0"], "impedance_pct"),
    (["transformer", "--load-kw", "5000", "--secondary-v", "240"], "exceeds the largest"),
])
def test_invalid_input_exits_2_with_friendly_message(capsys, argv, message):
    with pytest.raises(SystemExit) as exc:
        main(["fieldcalc", *argv])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("stormsim fieldcalc: error:")
    assert message in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("argv", [
    ["sag", "--span", "abc", "--weight", "0.5", "--tension", "1000"],     # not a number
    ["sag", "--span", "300", "--weight", "0.5"],                          # neither --tension nor --sag
    ["sag", "--span", "300", "--weight", "0.5", "--tension", "1", "--sag", "1"],  # both
    ["voltage-drop", "--phases", "2", "--current", "1", "--length", "1", "--r", "1", "--voltage", "1"],
    ["sling", "--load", "1000", "--angle", "60", "--legs", "two"],
    [],                                                                   # no calculation
])
def test_argparse_errors_exit_2(capsys, argv):
    with pytest.raises(SystemExit) as exc:
        main(["fieldcalc", *argv])
    assert exc.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_fieldcalc_help_mentions_disclaimer(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["fieldcalc", "--help"])
    assert exc.value.code == 0
    assert "SAFETY NOTICE" in capsys.readouterr().out


def test_top_level_help_lists_fieldcalc_and_existing_commands(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    for cmd in ["run", "compare", "strategies", "fieldcalc"]:
        assert cmd in out
