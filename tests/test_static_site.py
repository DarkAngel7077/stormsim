"""Tests for the static (GitHub Pages) build of the web page and its in-browser engine.

* ``docs/`` must hold byte-identical copies of ``src/stormsim/static/`` (see
  ``scripts/sync_docs.py``).
* ``index.html`` must use relative URLs only, so it works at ``/`` (``stormsim web``)
  and at ``/stormsim/`` (GitHub Pages).
* ``static/engine.js`` must give the same answers as the Python API. Those checks run
  the file under ``node`` or ``gjs`` when one is installed and are skipped otherwise
  (CI runners have no JS runtime); the static/regex checks always run.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import subprocess
import threading
import urllib.request
from pathlib import Path

import pytest

from stormsim import __version__, web

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "stormsim" / "static"
DOCS = ROOT / "docs"
ENGINE_JS = STATIC / "engine.js"
INDEX = STATIC / "index.html"

PUBLISHED = {
    "index.html": "index.html",
    "engine.js": "static/engine.js",
    "hero-linecrew.jpg": "static/hero-linecrew.jpg",
    "bg-powerlines.jpg": "static/bg-powerlines.jpg",
    "calc-lineman.jpg": "static/calc-lineman.jpg",
    "ATTRIBUTION.md": "static/ATTRIBUTION.md",
}
STRATEGIES = {"weighted", "backbone-first", "largest-outage", "critical-first", "nearest"}
PRESETS = ("light-wind", "major-windstorm", "heavy-ice")


def _load_sync_script():
    spec = importlib.util.spec_from_file_location("sync_docs", ROOT / "scripts" / "sync_docs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------- docs/ bundle
@pytest.mark.parametrize("src_name,dest_name", sorted(PUBLISHED.items()))
def test_docs_file_matches_source(src_name, dest_name):
    dest = DOCS / dest_name
    assert dest.is_file(), f"docs/{dest_name} is missing - run python scripts/sync_docs.py"
    assert dest.read_bytes() == (STATIC / src_name).read_bytes(), (
        f"docs/{dest_name} is out of date - run python scripts/sync_docs.py")


def test_docs_extras_present():
    assert (DOCS / ".nojekyll").is_file()
    # Hand-written docs stay next to the published page.
    assert (DOCS / "ARCHITECTURE.md").is_file()
    assert (DOCS / "sample-benchmark.txt").is_file()


def test_sync_script_agrees():
    sync = _load_sync_script()
    assert sync.FILES == PUBLISHED
    assert sync.problems() == []
    assert sync.main(["--check"]) == 0


def test_sync_script_check_reports_drift(tmp_path, monkeypatch):
    sync = _load_sync_script()
    monkeypatch.setattr(sync, "DOCS", tmp_path / "docs")
    assert len(sync.problems()) == len(PUBLISHED) + 1      # every file plus .nojekyll
    assert sync.main(["--check"]) == 1
    assert sync.main([]) == 0
    assert sync.problems() == []
    (tmp_path / "docs" / "static" / "engine.js").write_text("// stale", encoding="utf-8")
    assert sync.problems() == ["out of date: docs/static/engine.js (differs from src/stormsim/static/engine.js)"]


# -------------------------------------------------------- relative paths
def test_index_uses_relative_paths_only():
    html = INDEX.read_text(encoding="utf-8")
    # No root-relative /static/ or /api/ references anywhere (href, src, url(), fetch strings).
    assert not re.search(r"""(?:href|src)\s*=\s*["']/""", html)
    assert not re.search(r"""url\(\s*["']?/""", html)
    assert not re.search(r"""["'(]/(?:static|api)/""", html)
    for name in ("hero-linecrew.jpg", "bg-powerlines.jpg", "calc-lineman.jpg"):
        assert f'url("./static/{name}")' in html, name
    assert 'href="./static/ATTRIBUTION.md"' in html
    assert '<script src="./static/engine.js"></script>' in html
    # The API is called relative to the page; the health probe decides server vs browser.
    assert 'fetch("api/health"' in html
    assert 'api("api/compare"' in html and 'api("api/fieldcalc/"' in html
    assert "http://" not in html and "https://" not in html


def test_index_keeps_labels_and_badges():
    html = INDEX.read_text(encoding="utf-8")
    assert "Simulated planning &amp; training tool" in html
    assert "For training and reference only - never use for live field decisions." in html
    assert "All storm data is simulated." in html
    assert "Running in your browser (simulated)" in html
    assert "Connected to local StormSim server" in html
    # The engine script must come before the inline script, which stays the first bare <script>.
    assert html.index('src="./static/engine.js"') < html.index("<script>\n")


# ----------------------------------------------- engine.js static checks
def test_engine_js_static_smoke():
    js = ENGINE_JS.read_text(encoding="utf-8")
    assert f'var VERSION = "{__version__}";' in js
    assert f'"version": "{__version__}"' in js
    assert json.dumps(web.DISCLAIMER) in js
    assert json.dumps(web.SIMULATED_NOTE.split(" for ")[0])[1:-1] in js
    for strategy in STRATEGIES:
        assert f'"{strategy}"' in js, strategy
    for key, tool in web.TOOLS.items():
        assert json.dumps(key) in js and json.dumps(tool["title"]) in js, key
    for preset in web.PRESETS.values():
        assert json.dumps(preset["label"]) in js
    for name, (plan, desc) in web.PLAN_NAMES.items():
        assert json.dumps(plan) in js and json.dumps(desc) in js, name
    # Exported for browsers and for node/gjs; honest about simulation and RNG fidelity.
    assert "root.StormSimEngine = api" in js and "module.exports = api" in js
    assert "SIMULATED" in js and "bit-for-bit" in js
    assert "Synthetic" in js or "synthetic" in js
    # Zero dependencies: no imports, requires or network access.
    assert not re.search(r"\brequire\(|\bimport\s|fetch\(|XMLHttpRequest", js)


# ------------------------------------------------------- JS runtime checks
def _js_runtime() -> list[str] | None:
    node = shutil.which("node")
    if node:
        return [node]
    gjs = shutil.which("gjs")
    if gjs:
        return [gjs]
    return None


JS = _js_runtime()
needs_js = pytest.mark.skipif(JS is None, reason="no JavaScript runtime (node or gjs) installed")

_HARNESS = """
var __out = (typeof print === "function") ? print : function (s) { console.log(s); };
var E = globalThis.StormSimEngine;
var __results = __REQUESTS__.map(function (req) {
  try {
    if (req[0] === "config") { return { ok: E.CONFIG, version: E.VERSION }; }
    if (req[0] === "compare") { return { ok: E.compare(req[1]) }; }
    return { ok: E.fieldcalc(req[1], req[2]) };
  } catch (e) {
    return e && e.friendly ? { error: e.message } : { crash: String(e && e.stack || e) };
  }
});
__out(JSON.stringify(__results));
"""


def run_js(requests: list, tmp_path: Path) -> list:
    script = tmp_path / "run_engine.js"
    script.write_text(ENGINE_JS.read_text(encoding="utf-8") + "\n" +
                      _HARNESS.replace("__REQUESTS__", json.dumps(requests)), encoding="utf-8")
    proc = subprocess.run(JS + [str(script)], capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("[")]
    assert lines, proc.stdout + proc.stderr
    return json.loads(lines[-1])


def assert_same(js, py, path="$"):
    """Deep equality, with floats compared to 1e-9 (relative) - the JS port may differ in the last bit."""
    if isinstance(py, bool) or isinstance(js, bool) or py is None or js is None:
        assert js == py, f"{path}: {js!r} != {py!r}"
    elif isinstance(py, (int, float)) and isinstance(js, (int, float)):
        assert math.isclose(js, py, rel_tol=1e-9, abs_tol=1e-9), f"{path}: {js!r} != {py!r}"
    elif isinstance(py, dict):
        assert isinstance(js, dict) and set(js) == set(py), f"{path}: keys {sorted(js)} != {sorted(py)}"
        for k in py:
            assert_same(js[k], py[k], f"{path}.{k}")
    elif isinstance(py, (list, tuple)):
        assert isinstance(js, list) and len(js) == len(py), f"{path}: {js!r} != {py!r}"
        for i, (a, b) in enumerate(zip(js, py)):
            assert_same(a, b, f"{path}[{i}]")
    else:
        assert js == py, f"{path}: {js!r} != {py!r}"


def python_answer(fn, *args):
    try:
        return {"ok": fn(*args)}
    except web.InputError as exc:
        return {"error": str(exc)}


@needs_js
def test_engine_js_syntax(tmp_path):
    if Path(JS[0]).name.startswith("node"):
        proc = subprocess.run(JS + ["--check", str(ENGINE_JS)], capture_output=True, text=True, timeout=60)
    else:  # gjs has no --check; loading the file parses and runs it (it only defines the engine).
        proc = subprocess.run(JS + [str(ENGINE_JS)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


@needs_js
def test_engine_config_matches_server(tmp_path):
    [answer] = run_js([["config"]], tmp_path)
    assert answer["version"] == __version__
    expected = {
        "version": __version__, "tools": web.TOOLS, "presets": web.PRESETS,
        "default_preset": web.DEFAULT_PRESET,
        "limits": {k: {"min": lo, "max": hi, "default": d} for k, (lo, hi, d) in web.COMPARE_LIMITS.items()},
        "disclaimer": web.DISCLAIMER,
    }
    assert answer["ok"] == json.loads(json.dumps(expected))


FIELDCALC_CASES = [
    # (tool, params) - strings like the page sends, numbers like a JSON client, and bad input.
    ("sag", {"mode": "sag", "span": "300", "weight": "0.5", "tension": "1000"}),
    ("sag", {"mode": "tension", "span": 300, "weight": 0.5, "sag": 5.6}),
    ("sag", {"mode": "sag", "span": "100", "weight": "2", "tension": "100"}),          # sag/span warning
    ("sag", {"mode": "tension", "span": "1,250", "weight": "1.094", "sag": "40"}),
    ("sag", {"mode": "sag", "span": "0", "weight": "0.5", "tension": "1000"}),          # error
    ("sag", {"mode": "sideways", "span": "300"}),                                       # error
    ("sag", {"mode": "sag", "span": "abc", "weight": "0.5", "tension": "1000"}),        # error
    ("voltage-drop", {"phases": 1, "current": "100", "length": "150", "r": "0.2", "x": "0.05", "pf": "0.9", "voltage": "240"}),
    ("voltage-drop", {"phases": "3", "current": "200", "length": "500", "r": "0.3", "x": "", "pf": "0.85", "voltage": "208"}),
    ("voltage-drop", {"phases": 1, "current": "50", "length": "200", "r": "0.2", "pf": "1", "voltage": "240"}),
    ("voltage-drop", {"phases": 1, "current": "100", "length": "150", "r": "0.2", "pf": "1.5", "voltage": "240"}),
    ("voltage-drop", {"phases": 1, "current": "1000", "length": "5000", "r": "1", "pf": "1", "voltage": "120"}),
    ("voltage-drop", {"phases": 2, "current": "1", "length": "1", "r": "1", "pf": "1", "voltage": "1"}),
    ("fault-current", {"phases": 1, "kva": "50", "voltage": "240", "impedance": "2"}),
    ("fault-current", {"phases": 3, "kva": "500", "voltage": "480", "impedance": "5.75"}),
    ("fault-current", {"phases": 3, "kva": "75", "voltage": "208", "impedance": "0.5"}),
    ("fault-current", {"phases": 3, "kva": "75", "voltage": "208", "impedance": "150"}),
    ("transformer", {"phases": 1, "load_kw": "40", "secondary_v": "240", "pf": "0.9", "demand_factor": "0.8",
                     "growth_pct": "25", "primary_v": "7200"}),
    ("transformer", {"phases": 3, "load_kw": "100", "secondary_v": "480", "pf": "0.9", "demand_factor": "1",
                     "growth_pct": "", "primary_v": "120"}),
    ("transformer", {"phases": 1, "load_kw": "44.9", "secondary_v": "240", "pf": "1", "demand_factor": "1"}),
    ("transformer", {"phases": 1, "load_kw": "5000", "secondary_v": "240", "pf": "0.9", "demand_factor": "1"}),
    ("transformer", {"phases": 1, "load_kw": "40", "secondary_v": "240", "pf": "0", "demand_factor": "1"}),
    ("sling", {"load": "2000", "angle": "60", "legs": "2", "wll": "4000"}),
    ("sling", {"load": "5000", "angle": "40", "legs": "4", "wll": "500"}),
    ("sling", {"load": "800", "angle": "90", "legs": "1", "wll": ""}),
    ("sling", {"load": "2000", "angle": "20", "legs": "2"}),
    ("sling", {"load": "2000", "angle": "60", "legs": "1"}),
    ("sling", {"load": "2000", "angle": "60", "legs": "5"}),
    ("sling", {"load": "2000", "angle": "60", "legs": "2.5"}),
    ("sling", {"load": "2000", "angle": "95", "legs": "2"}),
    ("mad", {"kv": "12.47"}),
    ("mad", {"kv": "0.2"}),
    ("mad", {"kv": "0.05"}),
    ("mad", {"kv": "0.3"}),
    ("mad", {"kv": "34.5"}),
    ("mad", {"kv": 72.5}),
    ("mad", {"kv": "0.04"}),
    ("mad", {"kv": "115"}),
    ("mad", {"kv": "-1"}),
    ("mad", {"kv": ""}),
    ("mad", {"kv": "1e10"}),
]


@needs_js
def test_engine_fieldcalc_matches_python(tmp_path):
    answers = run_js([["fieldcalc", tool, params] for tool, params in FIELDCALC_CASES], tmp_path)
    tools_seen = set()
    for (tool, params), js in zip(FIELDCALC_CASES, answers):
        py = python_answer(web.fieldcalc_payload, tool, params)
        assert "crash" not in js, (tool, params, js)
        if "ok" in js:
            assert js["ok"].pop("engine") == "browser"
            tools_seen.add(tool)
        assert_same(js, json.loads(json.dumps(py)), f"{tool} {params}")
    assert tools_seen == set(web.TOOLS)


@needs_js
def test_engine_fieldcalc_unknown_tool(tmp_path):
    [js] = run_js([["fieldcalc", "flux-capacitor", {}]], tmp_path)
    assert js == python_answer(web.fieldcalc_payload, "flux-capacitor", {})


COMPARE_CASES = [
    {"preset": "light-wind", "size": "small", "seeds": 2},
    {"preset": "major-windstorm", "size": "small", "seeds": 2},
    {"preset": "heavy-ice", "size": "small", "seeds": 2, "line_crews": 3, "tree_crews": 1, "assessment_crews": 1},
    {"preset": "heavy-ice", "size": "medium", "seeds": 1, "line_crews": 6, "tree_crews": 3, "assessment_crews": 0},
    {"preset": "major-windstorm", "size": "medium", "seeds": 1, "storm": "ice", "severity": "extreme"},
]


@needs_js
def test_engine_compare_matches_python(tmp_path):
    answers = run_js([["compare", params] for params in COMPARE_CASES], tmp_path)
    for params, js in zip(COMPARE_CASES, answers):
        assert "ok" in js, (params, js)
        assert js["ok"].pop("engine") == "browser"
        py = json.loads(json.dumps(web.compare_payload(dict(params))))
        assert_same(js["ok"], py, json.dumps(params))


@needs_js
def test_engine_compare_all_presets_and_sizes(tmp_path):
    cases = [{"preset": p, "size": s, "seeds": 1} for p in PRESETS for s in ("small", "medium", "large")]
    cases.append({"preset": "heavy-ice", "size": "large", "seeds": 5, "line_crews": 20, "tree_crews": 15,
                  "assessment_crews": 10})
    answers = run_js([["compare", c] for c in cases], tmp_path)
    for params, js in zip(cases, answers):
        assert "ok" in js, (params, js)
        data = js["ok"]
        assert data["simulated"] is True and "simulated" in data["note"]
        assert {p["key"] for p in data["plans"]} == STRATEGIES
        saidi = [p["saidi_minutes"] for p in data["plans"]]
        assert saidi == sorted(saidi)
        assert data["best"]["overall"]["key"] == data["plans"][0]["key"]
        assert data["inputs"]["preset"] == params["preset"] and data["inputs"]["size"] == params["size"]
    big = answers[-1]["ok"]["inputs"]
    assert big["seeds"] == web.MAX_SEEDS_LARGE and big["seeds_requested"] == 5
    assert (big["line_crews"], big["tree_crews"], big["assessment_crews"]) == (20, 15, 10)


@needs_js
@pytest.mark.parametrize("params", [
    {"line_crews": "nan"}, {"tree_crews": "-1"}, {"line_crews": "500"}, {"line_crews": "0"},
    {"assessment_crews": "lots"}, {"seeds": "2.5"}, {"size": "huge"}, {"preset": "tornado"},
    {"severity": "apocalyptic"}, {"line_crews": ""}, {"line_crews": True},
])
def test_engine_compare_rejects_bad_input_like_python(tmp_path, params):
    [js] = run_js([["compare", params]], tmp_path)
    assert js == python_answer(web.compare_payload, dict(params))


# -------------------------------------------- local server still serves it
@pytest.fixture(scope="module")
def base_url():
    server = web.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_serves_engine_js(base_url):
    with urllib.request.urlopen(base_url + "/static/engine.js", timeout=10) as resp:
        assert resp.status == 200
        assert resp.headers["Content-Type"] == "text/javascript; charset=utf-8"
        assert resp.read() == ENGINE_JS.read_bytes()


def test_server_page_allows_engine_script(base_url):
    with urllib.request.urlopen(base_url + "/", timeout=10) as resp:
        csp = resp.headers["Content-Security-Policy"]
        html = resp.read().decode("utf-8")
    script_src = re.search(r"script-src ([^;]+);", csp).group(1).split()
    assert "'self'" in script_src and any(s.startswith("'sha256-") for s in script_src)
    assert '<script src="./static/engine.js"></script>' in html
    assert "/*__CONFIG__*/null" not in html and "__VERSION__" not in html
