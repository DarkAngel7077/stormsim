"""``stormsim web`` - a small, friendly browser interface (standard library only).

One self-contained page (``static/index.html``, no CDN, works offline) talks to
a tiny JSON API served by :class:`http.server.ThreadingHTTPServer`:

==============================  ==============================================
Endpoint                        What it does
==============================  ==============================================
``GET /``                       the page
``GET /static/<name>``          the page's photos, their attribution and the
                                in-browser engine ``engine.js`` (fixed whitelist
                                of file names, nothing else)
``GET /api/health``             ``{"status": "ok", "version": ...}``
``GET|POST /api/compare``       runs :func:`stormsim.scenario.compare` on a
                                simulated town and names the best plans
``GET|POST /api/fieldcalc/X``   runs one :mod:`stormsim.fieldcalc` calculation
==============================  ==============================================

All the math lives in the existing engine and fieldcalc modules; this module
only validates input, calls them, and turns the answers into plain English.

The page uses relative URLs only (``./static/...``, ``api/...``), so the very
same ``index.html`` also works as a static site (GitHub Pages, see ``docs/``).
There it finds no ``api/health`` and falls back to ``static/engine.js``, a
JavaScript port of the same simulated engine and calculators.
Bad input gets HTTP 400 with ``{"error": "<plain-English message>"}``;
anything unexpected gets a generic 500 - never a traceback.
"""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import math
import os
import re
import socket
import sys
import threading
import webbrowser
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .engine import CrewConfig
from .fieldcalc import (
    DISCLAIMER, FieldCalcError, fault_current, minimum_approach_distance, sag_from_tension,
    size_transformer, sling_tension, tension_from_sag, voltage_drop,
)
from .grid import GRID_PRESETS
from .scenario import Scenario, compare
from .storm import SEVERITY_LEVELS, StormConfig, StormType

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8789
MAX_BODY_BYTES = 16 * 1024
MAX_NUMBER = 1e9


class InputError(ValueError):
    """Bad input from the browser; the message is shown to the user as-is."""


# --------------------------------------------------------------------------
# Storm comparison
# --------------------------------------------------------------------------

#: One-click presets shown as big buttons on the page.
PRESETS: dict[str, dict[str, str]] = {
    "light-wind": {"label": "Light Wind Callout", "storm": "wind", "severity": "light"},
    "major-windstorm": {"label": "Major Windstorm", "storm": "wind", "severity": "severe"},
    "heavy-ice": {"label": "Heavy Ice Storm", "storm": "ice", "severity": "severe"},
}
DEFAULT_PRESET = "major-windstorm"

#: Engine strategy name -> (plain-English plan name, one-line description).
PLAN_NAMES: dict[str, tuple[str, str]] = {
    "weighted": ("Balanced Priority (Weighted)",
                 "Balances customers, critical sites and travel time."),
    "backbone-first": ("Main Lines First (Backbone)",
                       "Fixes the main lines out of the substation before side streets."),
    "critical-first": ("Hospitals & Critical Sites First",
                       "Hospitals, then water pumps, then shelters, then everyone else."),
    "largest-outage": ("Biggest Outages First",
                       "Always fixes whatever turns the most customers back on."),
    "nearest": ("Closest Job First", "Always drives to the nearest job to cut travel time."),
}

#: name -> (minimum, maximum, default). Capped so one request stays a few seconds.
COMPARE_LIMITS: dict[str, tuple[int, int, int]] = {
    "line_crews": (1, 20, 4),
    "tree_crews": (0, 15, 2),
    "assessment_crews": (0, 10, 2),
    "seeds": (1, 5, 3),
}
COMPARE_LABELS = {
    "line_crews": "Number of line crews",
    "tree_crews": "Number of tree crews",
    "assessment_crews": "Number of troublemen / assessors",
    "seeds": "Number of practice storms",
}
#: A large town takes longest to simulate, so it runs at most this many storms.
MAX_SEEDS_LARGE = 3
SIZE_LABELS = {"small": "Small", "medium": "Medium", "large": "Large"}

SIMULATED_NOTE = (
    "The town, the storm and the damage are simulated (made up by the computer) for "
    "planning practice. Results show how the plans compare with each other, not what "
    "would happen on a real system."
)

# Limit how many comparisons run at once so a busy page can't overload the machine.
_COMPARE_SLOTS = threading.BoundedSemaphore(2)


def _whole_number(label: str, value: Any, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        raise InputError(f"{label} must be a whole number.")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise InputError(f"{label} is missing. Please enter a whole number.")
        try:
            value = float(text)
        except ValueError:
            raise InputError(f"{label} must be a whole number (you entered \"{text[:20]}\").") from None
    if not isinstance(value, (int, float)):
        raise InputError(f"{label} must be a whole number.")
    if not math.isfinite(value):
        raise InputError(f"{label} must be a real number.")
    if value < 0:
        raise InputError(f"{label} can't be negative.")
    if value != int(value):
        raise InputError(f"{label} must be a whole number, not a fraction.")
    value = int(value)
    if value < lo or value > hi:
        raise InputError(f"{label} must be between {lo} and {hi}.")
    return value


def _choice(label: str, value: Any, choices: list[str]) -> str:
    text = str(value).strip().lower() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    if text not in choices:
        raise InputError(f"{label} must be one of: {', '.join(choices)}.")
    return text


def parse_compare_params(params: dict[str, Any]) -> dict[str, Any]:
    """Validate the comparison inputs; raise :class:`InputError` on bad input."""
    preset = _choice("Storm", params.get("preset", DEFAULT_PRESET), list(PRESETS))
    storm = PRESETS[preset]["storm"]
    severity = PRESETS[preset]["severity"]
    if params.get("storm") not in (None, ""):
        storm = _choice("Storm type", params["storm"], [t.value for t in StormType])
    if params.get("severity") not in (None, ""):
        severity = _choice("Storm strength", params["severity"], list(SEVERITY_LEVELS))
    size = _choice("Service area size", params.get("size", "medium"), list(SIZE_LABELS))
    out: dict[str, Any] = {"preset": preset, "storm": storm, "severity": severity, "size": size}
    for name, (lo, hi, default) in COMPARE_LIMITS.items():
        raw = params.get(name, default)
        out[name] = _whole_number(COMPARE_LABELS[name], raw, lo, hi)
    out["seeds_requested"] = out["seeds"]
    if size == "large":
        out["seeds"] = min(out["seeds"], MAX_SEEDS_LARGE)
    return out


def _hours_text(hours: float | None) -> str:
    """Friendly duration: '45 minutes', '7.5 hours', '2.4 days (58 hours)'."""
    if hours is None:
        return "Not within 14 days"
    if hours < 1:
        minutes = round(hours * 60)
        return "None" if minutes == 0 else f"{minutes} minute{'s' if minutes != 1 else ''}"
    if hours < 48:
        return f"{hours:.1f} hours"
    return f"{hours / 24:.1f} days ({hours:,.0f} hours)"


def _sort_key(value: float | None) -> float:
    return math.inf if value is None else value


@lru_cache(maxsize=64)
def _run_compare(storm: str, severity: str, size: str, line: int, tree: int, assess: int,
                 seeds: int) -> dict[str, Any]:
    scenario = Scenario(
        grid=GRID_PRESETS[size],
        storm=StormConfig.build(storm, severity),
        crews=CrewConfig(line=line, tree=tree, assessment=assess),
    )
    return compare(scenario, list(range(1, seeds + 1))).to_dict()


def compare_payload(params: dict[str, Any]) -> dict[str, Any]:
    """Run the existing engine and describe the result in plain English."""
    p = parse_compare_params(params)
    if not _COMPARE_SLOTS.acquire(timeout=20):
        raise _Busy()
    try:
        raw = _run_compare(p["storm"], p["severity"], p["size"], p["line_crews"],
                           p["tree_crews"], p["assessment_crews"], p["seeds"])
    finally:
        _COMPARE_SLOTS.release()

    plans = []
    for s in raw["strategies"]:
        m = s["mean"]
        name, desc = PLAN_NAMES.get(s["strategy"], (s["strategy"], ""))
        saidi_h = m["saidi_min"] / 60
        plans.append({
            "key": s["strategy"], "name": name, "description": desc,
            "saidi_minutes": m["saidi_min"], "saidi_hours": round(saidi_h, 3),
            "saidi_text": _hours_text(saidi_h),
            "saifi": m["saifi"], "caidi_minutes": m["caidi_min"],
            "critical_hours": m["critical_max_hours"],
            "critical_text": _hours_text(m["critical_max_hours"]),
            "critical_avg_hours": m["critical_avg_hours"],
            "all_restored_hours": m["etr_hours"],
            "all_restored_text": _hours_text(m["etr_hours"]),
            "customer_hours": m["customer_hours"],
            "customer_hours_text": f"{m['customer_hours']:,.0f} customer-hours",
            "pct_restored_24h": m["pct_restored_24h"],
            "storms_won": s["wins"],
        })
    plans.sort(key=lambda r: (r["saidi_minutes"], r["key"]))

    overall = plans[0]
    critical = min(plans, key=lambda r: (_sort_key(r["critical_hours"]),
                                         _sort_key(r["critical_avg_hours"]), r["saidi_minutes"]))
    cleanup = min(plans, key=lambda r: (_sort_key(r["all_restored_hours"]), r["saidi_minutes"]))

    if all(r["critical_hours"] == 0 for r in plans):
        critical_take = "No hospitals, water pumps or shelters lost power in this storm."
    elif critical["critical_hours"] is None:
        critical_take = "No plan got every critical site back within 14 days. Try adding crews."
    else:
        critical_take = (f"Every hospital, water pump and shelter back on in about "
                         f"{critical['critical_text']}.")
    if cleanup["all_restored_hours"] is None:
        cleanup_take = ("No plan got everyone back on within 14 days. Try adding crews "
                        "(tree crews are needed for trees on lines).")
    else:
        cleanup_take = f"Every customer back on in about {cleanup['all_restored_text']}."

    def pick(plan: dict, takeaway: str) -> dict:
        return {"key": plan["key"], "name": plan["name"], "takeaway": takeaway}

    n = len(raw["seeds"])
    preset_label = PRESETS[p["preset"]]["label"]
    custom = (p["storm"], p["severity"]) != (PRESETS[p["preset"]]["storm"], PRESETS[p["preset"]]["severity"])
    return {
        "version": __version__,
        "simulated": True,
        "note": SIMULATED_NOTE,
        "inputs": {
            "preset": p["preset"], "preset_label": "Custom storm" if custom else preset_label,
            "storm": p["storm"], "severity": p["severity"],
            "size": p["size"], "size_label": SIZE_LABELS[p["size"]],
            "line_crews": p["line_crews"], "tree_crews": p["tree_crews"],
            "assessment_crews": p["assessment_crews"],
            "seeds": n, "seeds_requested": p["seeds_requested"],
        },
        "town": {
            "customers": round(sum(raw["customers_per_seed"]) / n),
            "customers_out": round(sum(raw["customers_interrupted_per_seed"]) / n),
            "damage_spots": round(sum(raw["faults_per_seed"]) / n),
            "storms_averaged": n,
        },
        "best": {
            "overall": pick(overall, f"Lowest average wait: about {overall['saidi_text']} per customer."),
            "critical": pick(critical, critical_take),
            "cleanup": pick(cleanup, cleanup_take),
        },
        "plans": plans,
    }


# --------------------------------------------------------------------------
# Field calculators
# --------------------------------------------------------------------------

def _num(name: str, label: str, unit: str, default: float | None, *, required: bool = True,
         integer: bool = False, help: str = "", show_if: dict | None = None) -> dict:
    return {"name": name, "label": label, "unit": unit, "kind": "int" if integer else "number",
            "default": default, "required": required, "help": help, "show_if": show_if}


def _pick(name: str, label: str, choices: list[tuple[Any, str]], default: Any, help: str = "") -> dict:
    return {"name": name, "label": label, "kind": "choice", "default": default,
            "choices": [[v, t] for v, t in choices], "required": True, "help": help, "show_if": None}


_PHASES = [(1, "Single-phase"), (3, "Three-phase")]

#: Everything the page needs to draw each calculator (injected into the HTML).
TOOLS: dict[str, dict[str, Any]] = {
    "sag": {
        "title": "Wire Sag",
        "blurb": "How far a wire droops in the middle of a level span, or how tight it is pulled.",
        "fields": [
            _pick("mode", "What do you want to find?", [("sag", "Find the sag"), ("tension", "Find the tension")], "sag"),
            _num("span", "Span length (pole to pole)", "feet", 300),
            _num("weight", "Wire weight", "pounds per foot", 0.5, help="From the conductor data sheet."),
            _num("tension", "Pulling tension", "pounds", 1000, show_if={"mode": "sag"}),
            _num("sag", "Measured sag", "feet", 5.6, show_if={"mode": "tension"}),
        ],
    },
    "voltage-drop": {
        "title": "Voltage Drop",
        "blurb": "How much voltage is lost along a run of wire to the load.",
        "fields": [
            _pick("phases", "Service type", _PHASES, 1),
            _num("current", "Load current", "amps", 100),
            _num("length", "Length of run (one way)", "feet", 150),
            _num("r", "Wire resistance", "ohms per 1,000 feet", 0.2, help="From the conductor data sheet."),
            _num("x", "Wire reactance", "ohms per 1,000 feet", 0.05, required=False,
                 help="Leave blank or 0 if you don't know it."),
            _num("pf", "Power factor", "0 to 1", 0.9, help="1 for heaters and lights; about 0.8 to 0.9 for motors."),
            _num("voltage", "System voltage", "volts", 240, help="Line-to-line for three-phase."),
        ],
    },
    "fault-current": {
        "title": "Fault Current",
        "blurb": "The most current a short circuit right at the transformer could draw (worst case).",
        "fields": [
            _pick("phases", "Transformer type", _PHASES, 1),
            _num("kva", "Transformer size", "kVA", 50),
            _num("voltage", "Secondary voltage", "volts", 240, help="Line-to-line for three-phase."),
            _num("impedance", "Nameplate impedance", "percent", 2.0, help="Printed on the nameplate as %Z."),
        ],
    },
    "transformer": {
        "title": "Transformer Size",
        "blurb": "Which standard transformer size covers a load, and its full-load amps.",
        "fields": [
            _pick("phases", "Transformer type", _PHASES, 1),
            _num("load_kw", "Connected load", "kW", 40),
            _num("secondary_v", "Secondary voltage", "volts", 240),
            _num("pf", "Power factor", "0 to 1", 0.9),
            _num("demand_factor", "Demand factor", "0 to 1", 1.0,
                 help="1 means everything runs at once. Lower if loads take turns."),
            _num("growth_pct", "Room for growth", "percent", 0, required=False),
            _num("primary_v", "Primary voltage (optional)", "volts", 7200, required=False,
                 help="Fill in to also see primary amps."),
        ],
    },
    "sling": {
        "title": "Sling & Rigging Load",
        "blurb": "How hard each sling leg is pulled, based on the load and the sling angle.",
        "fields": [
            _num("load", "Total load weight", "pounds", 2000),
            _num("angle", "Sling angle from horizontal", "degrees (30 to 90)", 60,
                 help="90 means straight up and down. Flatter angles pull much harder."),
            _num("legs", "Number of legs carrying the load", "1 to 4", 2, integer=True),
            _num("wll", "Rated capacity of one leg (optional)", "pounds", 4000, required=False,
                 help="The working load limit on the sling tag."),
        ],
    },
    "mad": {
        "title": "Safe Approach Distance",
        "blurb": "Minimum approach distance from OSHA Table R-6 (training snapshot, up to 72.5 kV).",
        "fields": [
            _num("kv", "Line voltage (phase to phase)", "kV", 12.47, help="For example 12.47, 13.2 or 34.5."),
        ],
    },
}


def _run_sag(v: dict) -> Any:
    if v["mode"] == "tension":
        return tension_from_sag(v["span"], v["weight"], v["sag"])
    return sag_from_tension(v["span"], v["weight"], v["tension"])


TOOL_FUNCS: dict[str, Callable[[dict], Any]] = {
    "sag": _run_sag,
    "voltage-drop": lambda v: voltage_drop(v["current"], v["length"], v["r"], v["voltage"], v["phases"],
                                           v["x"] if v["x"] is not None else 0.0, v["pf"]),
    "fault-current": lambda v: fault_current(v["kva"], v["voltage"], v["impedance"], v["phases"]),
    "transformer": lambda v: size_transformer(
        v["load_kw"], v["secondary_v"], v["phases"], v["pf"], v["demand_factor"],
        v["growth_pct"] if v["growth_pct"] is not None else 0.0, v["primary_v"]),
    "sling": lambda v: sling_tension(v["load"], v["angle"], v["legs"], v["wll"]),
    "mad": lambda v: minimum_approach_distance(v["kv"]),
}

#: fieldcalc parameter names -> the labels used on the page (for error messages).
_PARAM_LABELS = {
    "span_ft": "Span length", "weight_lb_per_ft": "Wire weight", "tension_lb": "Pulling tension",
    "sag_ft": "Measured sag", "current_a": "Load current", "length_ft": "Length of run",
    "r_ohm_per_kft": "Wire resistance", "x_ohm_per_kft": "Wire reactance", "nominal_v": "System voltage",
    "power_factor": "Power factor", "kva": "Transformer size", "voltage_v": "Voltage",
    "impedance_pct": "Nameplate impedance", "load_kw": "Connected load", "secondary_v": "Secondary voltage",
    "primary_v": "Primary voltage", "demand_factor": "Demand factor", "growth_pct": "Room for growth",
    "required_kva": "Required size", "load_lb": "Total load weight", "angle_deg": "Sling angle",
    "legs": "Number of legs", "wll_lb": "Rated capacity", "voltage_kv": "Line voltage", "phases": "Service type",
}


def friendly_calc_error(message: str) -> str:
    """Turn a :class:`FieldCalcError` message into plainer English."""
    text = message
    for param, label in sorted(_PARAM_LABELS.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"\b{re.escape(param)}\b", label, text)
    text = re.sub(r"must be within \[([^,\]]+), ([^\]]+)\]", r"must be between \1 and \2", text)
    text = re.sub(r"must be within \(([^,\]]+), ([^\]]+)\]", r"must be more than \1 and no more than \2", text)
    text = re.sub(r", got (.+)$", r" (you entered \1)", text)
    text = text[:1].upper() + text[1:]
    return text if text.endswith(".") else text + "."


def _field_number(field: dict, raw: Any) -> float | int | None:
    label = field["label"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if field["required"]:
            raise InputError(f"Please fill in \"{label}\".")
        return None
    if isinstance(raw, bool):
        raise InputError(f"\"{label}\" must be a number.")
    if isinstance(raw, str):
        text = raw.strip().replace(",", "")
        try:
            value = float(text)
        except ValueError:
            raise InputError(f"\"{label}\" must be a number (you entered \"{raw.strip()[:20]}\").") from None
    elif isinstance(raw, (int, float)):
        value = float(raw)
    else:
        raise InputError(f"\"{label}\" must be a number.")
    if not math.isfinite(value):
        raise InputError(f"\"{label}\" must be a real number.")
    if value < 0:
        raise InputError(f"\"{label}\" can't be negative.")
    if value > MAX_NUMBER:
        raise InputError(f"\"{label}\" is too large.")
    if field["kind"] == "int":
        if value != int(value):
            raise InputError(f"\"{label}\" must be a whole number.")
        return int(value)
    return value


def parse_tool_params(tool: str, params: dict[str, Any]) -> dict[str, Any]:
    spec = TOOLS[tool]
    values: dict[str, Any] = {}
    for field in spec["fields"]:
        if field["kind"] == "choice":
            raw = params.get(field["name"], field["default"])
            allowed = {str(v): v for v, _ in field["choices"]}
            key = str(raw).strip().lower() if isinstance(raw, (str, int)) and not isinstance(raw, bool) else None
            if key not in allowed:
                names = " or ".join(t for _, t in field["choices"])
                raise InputError(f"\"{field['label']}\" must be {names}.")
            values[field["name"]] = allowed[key]
    for field in spec["fields"]:
        if field["kind"] == "choice":
            continue
        cond = field["show_if"]
        if cond and any(values.get(k) != want for k, want in cond.items()):
            values[field["name"]] = None
            continue
        values[field["name"]] = _field_number(field, params.get(field["name"]))
    return values


def fieldcalc_payload(tool: str, params: dict[str, Any]) -> dict[str, Any]:
    if tool not in TOOLS:
        raise InputError(f"There is no calculator called that. Choose one of: {', '.join(TOOLS)}.")
    values = parse_tool_params(tool, params)
    try:
        result = TOOL_FUNCS[tool](values)
    except FieldCalcError as exc:
        raise InputError(friendly_calc_error(str(exc))) from None
    return {
        "tool": tool,
        "title": TOOLS[tool]["title"],
        "name": result.name,
        "answer": result.display_value,
        "value": result.value,
        "units": result.units,
        "formula": result.formula,
        "warnings": list(result.warnings),
        "reference": result.reference,
        "extra": {k: v for k, v in result.extra.items() if k != "display"},
        "inputs": dict(result.inputs),
        "disclaimer": DISCLAIMER,
        "version": __version__,
    }


# --------------------------------------------------------------------------
# HTML page
# --------------------------------------------------------------------------

def _load_page() -> tuple[bytes, str]:
    """Return the page bytes and the CSP hash of its single inline script."""
    html = resources.files("stormsim").joinpath("static/index.html").read_text(encoding="utf-8")
    config = {
        "version": __version__, "tools": TOOLS, "presets": PRESETS, "default_preset": DEFAULT_PRESET,
        "limits": {k: {"min": lo, "max": hi, "default": d} for k, (lo, hi, d) in COMPARE_LIMITS.items()},
        "disclaimer": DISCLAIMER,
    }
    blob = json.dumps(config).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html = html.replace("/*__CONFIG__*/null", blob, 1).replace("__VERSION__", __version__)
    match = re.search(r"<script>(.*?)</script>", html, re.S)
    script = match.group(1) if match else ""
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    return html.encode("utf-8"), f"'sha256-{digest}'"


_PAGE_CACHE: tuple[bytes, str] | None = None

#: The only files served from ``static/`` (exact names; no directories, no paths).
STATIC_FILES: dict[str, str] = {
    "hero-linecrew.jpg": "image/jpeg",
    "bg-powerlines.jpg": "image/jpeg",
    "calc-lineman.jpg": "image/jpeg",
    "ATTRIBUTION.md": "text/plain; charset=utf-8",
    "engine.js": "text/javascript; charset=utf-8",
}
STATIC_CACHE_SECONDS = 86400


@lru_cache(maxsize=len(STATIC_FILES))
def static_file(name: str) -> bytes:
    """Bytes of a whitelisted static file (read from the installed package)."""
    if name not in STATIC_FILES:
        raise KeyError(name)
    return resources.files("stormsim").joinpath("static", name).read_bytes()


def page() -> tuple[bytes, str]:
    global _PAGE_CACHE
    if _PAGE_CACHE is None:
        _PAGE_CACHE = _load_page()
    return _PAGE_CACHE


NOT_FOUND_HTML = b"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Page not found - StormSim</title>
<style>body{font:20px/1.5 system-ui,sans-serif;background:#1A2129;color:#1A2129;margin:0;padding:40px 16px}
main{max-width:600px;margin:auto;background:#fff;border:2px solid #CBD2D9;border-left:10px solid #D97706;
border-radius:4px;padding:24px}h1{font-family:"Arial Black",Arial,sans-serif;text-transform:uppercase}
a{display:inline-block;margin-top:12px;padding:14px 22px;background:#C2410C;color:#fff;border:3px solid #7C2D12;
border-radius:4px;text-decoration:none;font-weight:800}</style></head><body><main><h1>Page not found</h1>
<p>We couldn't find that page. It may have been mistyped.</p><a href="/">Go to the StormSim home page</a>
</main></body></html>"""


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

class StormSimHandler(BaseHTTPRequestHandler):
    quiet = True

    def version_string(self) -> str:
        return "StormSim"

    # -- plumbing --------------------------------------------------------
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        if not self.quiet:
            super().log_message(format, *args)

    def _send(self, status: int, body: bytes, content_type: str, csp: str | None = None,
              cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Security-Policy", csp or "default-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _read_params(self, query: str) -> dict[str, Any]:
        params: dict[str, Any] = {k: v[-1] for k, v in parse_qs(query, keep_blank_values=True).items()}
        if self.command != "POST":
            return params
        if self.headers.get("Transfer-Encoding"):
            raise InputError("Please send the request with a normal Content-Length.")
        length_text = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(length_text)
        except ValueError:
            raise InputError("The request had an invalid size.") from None
        if length < 0:
            raise InputError("The request had an invalid size.")
        if length > MAX_BODY_BYTES:
            raise _TooLarge()
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            return params
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype == "application/x-www-form-urlencoded" and raw.lstrip()[:1] not in (b"{", b"["):
            params.update({k: v[-1] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()})
            return params
        try:
            body = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except (ValueError, UnicodeDecodeError):
            raise InputError("The information sent was not readable (expected JSON).") from None
        if not isinstance(body, dict):
            raise InputError("The information sent was not readable (expected a JSON object).")
        params.update(body)
        return params

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        self._dispatch()

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch()

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch()

    def _method_not_allowed(self) -> None:
        self._error(HTTPStatus.METHOD_NOT_ALLOWED, "That action isn't supported. Please use the page.")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _method_not_allowed

    def _static(self, name: str) -> None:
        # Exact whitelist lookup on the raw (still percent-encoded) name, so "../x",
        # "%2e%2e/x", "a\b", "/etc/passwd" or "" can never match a real file.
        if name not in STATIC_FILES:
            return self._send(HTTPStatus.NOT_FOUND, NOT_FOUND_HTML, "text/html; charset=utf-8",
                              "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        if self.command == "POST":
            return self._method_not_allowed()
        ctype = STATIC_FILES[name]
        cache = f"public, max-age={STATIC_CACHE_SECONDS}" if ctype.startswith("image/") else "no-cache"
        return self._send(HTTPStatus.OK, static_file(name), ctype, cache=cache)

    def _dispatch(self) -> None:
        try:
            parts = urlsplit(self.path)
            path = parts.path
            if path in ("/", "/index.html"):
                if self.command == "POST":
                    return self._method_not_allowed()
                body, script_hash = page()
                # 'self' lets the page load static/engine.js (its static-site fallback).
                csp = (f"default-src 'none'; script-src {script_hash} 'self'; style-src 'unsafe-inline'; "
                       "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; "
                       "frame-ancestors 'none'")
                return self._send(HTTPStatus.OK, body, "text/html; charset=utf-8", csp)
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/favicon.ico":
                return self._send(HTTPStatus.NO_CONTENT, b"", "text/plain")
            if path == "/api/health":
                return self._json(HTTPStatus.OK, {"status": "ok", "version": __version__})
            if path == "/api/compare":
                return self._json(HTTPStatus.OK, compare_payload(self._read_params(parts.query)))
            if path.startswith("/api/fieldcalc/"):
                tool = path[len("/api/fieldcalc/"):]
                if tool not in TOOLS:
                    return self._error(HTTPStatus.NOT_FOUND, "There is no calculator by that name. "
                                       f"Choose one of: {', '.join(TOOLS)}.")
                return self._json(HTTPStatus.OK, fieldcalc_payload(tool, self._read_params(parts.query)))
            if path == "/api/fieldcalc":
                return self._json(HTTPStatus.OK, {"tools": TOOLS, "disclaimer": DISCLAIMER})
            if path.startswith("/api/"):
                return self._error(HTTPStatus.NOT_FOUND, "Sorry, that address doesn't exist.")
            return self._send(HTTPStatus.NOT_FOUND, NOT_FOUND_HTML, "text/html; charset=utf-8",
                              "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        except InputError as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except _TooLarge:
            self.close_connection = True
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        "That request was too large. Please use the form on the page.")
        except _Busy:
            self._error(HTTPStatus.SERVICE_UNAVAILABLE,
                        "StormSim is busy with other comparisons. Please try again in a moment.")
        except Exception:  # noqa: BLE001 - never show a traceback to the user
            if not self.quiet:
                import traceback
                traceback.print_exc()
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR,
                            "Something went wrong on our side. Please try again.")
            except Exception:  # noqa: BLE001 - client went away
                pass


class _TooLarge(Exception):
    pass


class _Busy(Exception):
    pass


def _reject_constant(name: str) -> Any:
    raise InputError("Numbers like NaN or Infinity aren't allowed. Please enter a real number.")


class StormSimServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, quiet: bool = True) -> StormSimServer:
    """Create (but do not start) the server. ``port=0`` picks a free port."""
    handler = type("Handler", (StormSimHandler,), {"quiet": quiet})
    cls = StormSimServer
    if ":" in host:
        cls = type("StormSimServer6", (StormSimServer,), {"address_family": socket.AF_INET6})
    page()  # load the page early so a packaging problem shows up at start-up
    return cls((host, port), handler)


def _display_plausible() -> bool:
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform.startswith(("win", "darwin")):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url, new=2)
    except Exception:  # noqa: BLE001 - a missing browser must never crash the server
        pass


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, open_browser: bool = True) -> int:
    """Run the web interface until Ctrl+C. Returns a process exit code."""
    try:
        server = make_server(host, port, quiet=True)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            print(f"Port {port} is already in use by another program.\n"
                  f"Try a different one, for example:  stormsim web --port {port + 1 if port < 65535 else 8790}",
                  file=sys.stderr)
        elif exc.errno in (errno.EACCES, errno.EPERM):
            print(f"StormSim isn't allowed to use port {port}. Try a number above 1024, "
                  f"for example:  stormsim web --port {DEFAULT_PORT}", file=sys.stderr)
        else:
            print(f"StormSim couldn't start on {host}:{port}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    real_port = server.server_address[1]
    shown_host = host if host not in ("", "0.0.0.0", "::") else "127.0.0.1"
    url_host = f"[{shown_host}]" if ":" in shown_host else shown_host
    url = f"http://{url_host}:{real_port}"
    print(f"StormSim is running at {url} - press Ctrl+C to stop", flush=True)
    if host in ("", "0.0.0.0", "::"):
        print("Note: other computers on your network can open this page too.", flush=True)
    if open_browser and _display_plausible():
        timer = threading.Timer(0.6, _open_browser, args=(url,))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStormSim stopped. Goodbye!", flush=True)
    finally:
        server.server_close()
    return 0
