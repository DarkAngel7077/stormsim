"""Tests for ``stormsim web``: a real server on an ephemeral port, driven with urllib."""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode

import pytest

from pathlib import Path

from stormsim import __version__, web
from stormsim.cli import build_parser
from stormsim.scenario import Scenario, compare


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


def request(url, data=None, method=None, headers=None):
    """Return (status, headers, body bytes) without raising on HTTP errors."""
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
    elif isinstance(data, str):
        data = data.encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as err:
        with err:
            return err.code, err.headers, err.read()


def get_json(url, data=None, method=None):
    status, headers, body = request(url, data, method)
    assert headers["Content-Type"].startswith("application/json")
    return status, json.loads(body)


def assert_friendly_error(status, payload, expected_status=400):
    assert status == expected_status
    assert set(payload) == {"error"}
    assert isinstance(payload["error"], str) and payload["error"]
    assert "Traceback" not in payload["error"]


# ------------------------------------------------------------------ page
def test_index_page(base_url):
    status, headers, body = request(base_url + "/")
    assert status == 200
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "script-src 'sha256-" in headers["Content-Security-Policy"]
    html = body.decode()
    for label in ("Storm Dispatch Board", "Field Math &amp; Safety", "Run Crew Plan Comparison",
                  "Light Wind Callout", "Major Windstorm", "Heavy Ice Storm", "Service Area Size",
                  "Line Crews", "Tree Crews", "Troublemen / Assessors", "Simulated planning &amp; training tool",
                  "Utility Storm Dispatch &amp; Field Math", "Answer Readout",
                  "Compare crew plans for a simulated storm, or run quick line-crew field math.",
                  "For training and reference only - never use for live field decisions.",
                  "Photos: FEMA, public domain - see", "All storm data is simulated."):
        assert label in html, label
    # Config is injected and the page needs nothing from the internet.
    assert "/*__CONFIG__*/null" not in html and "Safe Approach Distance" in html
    assert "http://" not in html and "https://" not in html


def test_page_config_matches_tools():
    html, _ = web.page()
    for tool in web.TOOLS.values():
        # The config is JSON with "&", "<" and ">" escaped so it can't break out of the script.
        assert tool["title"].replace("&", "\\u0026").encode() in html


def test_health(base_url):
    status, data = get_json(base_url + "/api/health")
    assert status == 200
    assert data == {"status": "ok", "version": __version__}


def test_head_request(base_url):
    status, headers, body = request(base_url + "/api/health", method="HEAD")
    assert status == 200 and body == b""


# --------------------------------------------------------------- compare
def check_comparison(data):
    assert data["simulated"] is True and "simulated" in data["note"]
    assert len(data["plans"]) == 5
    assert {p["key"] for p in data["plans"]} == set(web.PLAN_NAMES)
    saidi = [p["saidi_minutes"] for p in data["plans"]]
    assert saidi == sorted(saidi)
    names = {p["key"]: p["name"] for p in data["plans"]}
    assert names["critical-first"] == "Hospitals & Critical Sites First"
    for slot in ("overall", "critical", "cleanup"):
        assert data["best"][slot]["name"] in names.values()
        assert data["best"][slot]["takeaway"]
    assert data["best"]["overall"]["key"] == data["plans"][0]["key"]
    for p in data["plans"]:
        for key in ("saidi_text", "critical_text", "all_restored_text", "customer_hours_text"):
            assert isinstance(p[key], str) and p[key]


def test_compare_default_post(base_url):
    status, data = get_json(base_url + "/api/compare", {"seeds": 2})
    assert status == 200
    check_comparison(data)
    assert data["inputs"]["preset"] == "major-windstorm"
    assert data["inputs"]["size"] == "medium" and data["inputs"]["line_crews"] == 4


def test_compare_empty_post_uses_defaults(base_url):
    status, data = get_json(base_url + "/api/compare", method="POST", data=b"")
    assert status == 200
    assert data["inputs"]["seeds"] == 3


def test_compare_matches_engine(base_url):
    """The API must report exactly what scenario.compare computes."""
    status, data = get_json(base_url + "/api/compare?seeds=2&size=small")
    assert status == 200
    from stormsim.engine import CrewConfig
    from stormsim.grid import GRID_PRESETS
    from stormsim.storm import StormConfig
    raw = compare(Scenario(grid=GRID_PRESETS["small"], storm=StormConfig.build("wind", "severe"),
                           crews=CrewConfig(4, 2, 2)), [1, 2]).to_dict()
    expected = {s["strategy"]: s["mean"]["saidi_min"] for s in raw["strategies"]}
    assert {p["key"]: p["saidi_minutes"] for p in data["plans"]} == expected


@pytest.mark.parametrize("preset,storm,severity", [
    ("light-wind", "wind", "light"), ("major-windstorm", "wind", "severe"), ("heavy-ice", "ice", "severe"),
])
def test_compare_each_preset_get(base_url, preset, storm, severity):
    query = urlencode({"preset": preset, "seeds": 1, "size": "small", "line_crews": 3})
    status, data = get_json(f"{base_url}/api/compare?{query}")
    assert status == 200
    check_comparison(data)
    assert (data["inputs"]["storm"], data["inputs"]["severity"]) == (storm, severity)
    assert data["inputs"]["line_crews"] == 3


def test_compare_large_town_caps_storms():
    data = web.compare_payload({"size": "large", "seeds": 5, "preset": "light-wind"})
    assert data["inputs"]["seeds"] == web.MAX_SEEDS_LARGE
    assert data["inputs"]["seeds_requested"] == 5


@pytest.mark.parametrize("params", [
    {"line_crews": "nan"}, {"line_crews": "inf"}, {"tree_crews": "-1"}, {"line_crews": "500"},
    {"line_crews": "0"}, {"assessment_crews": "lots"}, {"seeds": "2.5"}, {"seeds": "99"},
    {"size": "huge"}, {"preset": "tornado"}, {"severity": "apocalyptic"}, {"line_crews": ""},
])
def test_compare_rejects_bad_query(base_url, params):
    status, data = get_json(f"{base_url}/api/compare?{urlencode(params)}")
    assert_friendly_error(status, data)


@pytest.mark.parametrize("body", [
    b"{not json", b"[1, 2]", b'"text"', b'{"line_crews": NaN}', b'{"line_crews": Infinity}',
    b'{"line_crews": -Infinity}', b'{"line_crews": 1e999}', b'{"line_crews": true}', b'{"line_crews": [4]}',
    b'{"tree_crews": -3}', b'{"line_crews": 1000}', b"\xff\xfe",
])
def test_compare_rejects_bad_json(base_url, body):
    status, data = get_json(base_url + "/api/compare", body, method="POST")
    assert_friendly_error(status, data)


def test_oversized_body_rejected(base_url):
    big = json.dumps({"padding": "x" * (web.MAX_BODY_BYTES + 10)})
    status, data = get_json(base_url + "/api/compare", big, method="POST")
    assert_friendly_error(status, data, 413)


# ------------------------------------------------------------- fieldcalc
def example_params(tool):
    return {f["name"]: f["default"] for f in web.TOOLS[tool]["fields"]}


@pytest.mark.parametrize("tool", list(web.TOOLS))
def test_fieldcalc_examples_post(base_url, tool):
    status, data = get_json(f"{base_url}/api/fieldcalc/{tool}", example_params(tool))
    assert status == 200
    assert data["tool"] == tool and data["answer"] and data["units"]
    assert data["formula"] and data["reference"]
    assert isinstance(data["warnings"], list)
    assert data["disclaimer"].startswith("SAFETY NOTICE")


@pytest.mark.parametrize("tool", list(web.TOOLS))
def test_fieldcalc_examples_get_strings(base_url, tool):
    params = {k: "" if v is None else str(v) for k, v in example_params(tool).items()}
    status, data = get_json(f"{base_url}/api/fieldcalc/{tool}?{urlencode(params)}")
    assert status == 200 and data["answer"]


def test_fieldcalc_values_match_library(base_url):
    from stormsim.fieldcalc import minimum_approach_distance, sag_from_tension, tension_from_sag
    _, data = get_json(f"{base_url}/api/fieldcalc/sag", {"mode": "sag", "span": 300, "weight": 0.5, "tension": 1000})
    assert data["value"] == sag_from_tension(300, 0.5, 1000).value == 5.625
    _, data = get_json(f"{base_url}/api/fieldcalc/sag",
                       {"mode": "tension", "span": 300, "weight": 0.5, "sag": "5.625"})
    assert data["value"] == tension_from_sag(300, 0.5, 5.625).value
    _, data = get_json(f"{base_url}/api/fieldcalc/mad", {"kv": "12.47"})
    assert data["answer"] == minimum_approach_distance(12.47).display_value
    assert any("OSHA" in w or "LIVE" in w for w in data["warnings"])


def test_fieldcalc_voltage_drop_warning(base_url):
    params = {"phases": 1, "current": 100, "length": 500, "r": 0.2, "pf": 1, "voltage": 240}
    status, data = get_json(f"{base_url}/api/fieldcalc/voltage-drop", params)
    assert status == 200 and data["value"] == 20
    assert any("5%" in w for w in data["warnings"])


@pytest.mark.parametrize("tool,override", [
    ("sag", {"span": "nan"}), ("sag", {"span": "inf"}), ("sag", {"span": -300}), ("sag", {"span": "abc"}),
    ("sag", {"span": None}), ("sag", {"weight": True}), ("sag", {"mode": "both"}),
    ("sag", {"span": 1e12}), ("voltage-drop", {"pf": 1.5}), ("voltage-drop", {"phases": 2}),
    ("fault-current", {"impedance": 0}), ("transformer", {"demand_factor": 2}),
    ("sling", {"angle": 20}), ("sling", {"legs": 1.5}), ("sling", {"legs": 9}), ("mad", {"kv": 500}),
    ("mad", {"kv": ""}),
])
def test_fieldcalc_rejects_bad_input(base_url, tool, override):
    params = {**example_params(tool), **override}
    status, data = get_json(f"{base_url}/api/fieldcalc/{tool}", params)
    assert_friendly_error(status, data)


def test_fieldcalc_error_message_is_plain(base_url):
    _, data = get_json(f"{base_url}/api/fieldcalc/voltage-drop", {**example_params("voltage-drop"), "pf": 1.5})
    assert data["error"] == "Power factor must be more than 0 and no more than 1 (you entered 1.5)."


def test_fieldcalc_bad_json(base_url):
    status, data = get_json(f"{base_url}/api/fieldcalc/sag", b'{"span": NaN}', method="POST")
    assert_friendly_error(status, data)


def test_unknown_tool(base_url):
    status, data = get_json(f"{base_url}/api/fieldcalc/flux-capacitor", {})
    assert_friendly_error(status, data, 404)
    assert "sag" in data["error"]


# ------------------------------------------------------- errors & safety
def test_unknown_api_path(base_url):
    status, data = get_json(base_url + "/api/nope")
    assert_friendly_error(status, data, 404)


def test_unknown_page_is_friendly_html_without_reflection(base_url):
    status, headers, body = request(base_url + "/%3Cscript%3Ealert(1)%3C/script%3E")
    assert status == 404
    assert headers["Content-Type"].startswith("text/html")
    assert b"Page not found" in body and b"<script>alert" not in body


def test_no_directory_or_file_serving(base_url):
    for path in ("/static/index.html", "/../pyproject.toml", "/src/stormsim/web.py", "/static/"):
        status, _, body = request(base_url + path)
        assert status == 404
        assert b"import" not in body


# ---------------------------------------------------------- static files
IMAGES = ("hero-linecrew.jpg", "bg-powerlines.jpg", "calc-lineman.jpg")


@pytest.mark.parametrize("name", IMAGES)
def test_static_images(base_url, name):
    status, headers, body = request(f"{base_url}/static/{name}")
    assert status == 200
    assert headers["Content-Type"] == "image/jpeg"
    assert headers["Cache-Control"] == "public, max-age=86400"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert body[:2] == b"\xff\xd8"
    assert 10_000 < len(body) < 400 * 1024
    assert int(headers["Content-Length"]) == len(body)


@pytest.mark.parametrize("name", IMAGES + ("ATTRIBUTION.md",))
def test_static_head(base_url, name):
    status, headers, body = request(f"{base_url}/static/{name}", method="HEAD")
    assert status == 200 and body == b""
    assert int(headers["Content-Length"]) == len(web.static_file(name))


def test_static_attribution(base_url):
    status, headers, body = request(base_url + "/static/ATTRIBUTION.md")
    assert status == 200
    assert headers["Content-Type"] == "text/plain; charset=utf-8"
    text = body.decode("utf-8")
    assert "public domain" in text.lower() and "FEMA" in text
    for name in IMAGES:
        assert name in text, name


@pytest.mark.parametrize("path", [
    "/static/", "/static", "/static/nope.jpg", "/static/index.html", "/static/../web.py",
    "/static/%2e%2e/web.py", "/static/..%2f..%2fpyproject.toml", "/static/%2E%2E%2Fweb.py",
    "/static/..\\web.py", "/static/..%5cweb.py", "/static//etc/passwd", "/static/static/hero-linecrew.jpg",
    "/static/hero-linecrew.jpg/", "/static/HERO-LINECREW.JPG", "/static/hero-linecrew.jpg%00",
    "/static/./hero-linecrew.jpg", "/static/__init__.py", "/static/fieldcalc",
])
def test_static_rejects_everything_else(base_url, path):
    status, _, body = request(base_url + path)
    assert status == 404, path
    assert b"import" not in body and b"[project]" not in body


def test_static_post_not_allowed(base_url):
    status, data = get_json(base_url + "/static/hero-linecrew.jpg", {}, method="POST")
    assert_friendly_error(status, data, 405)


def test_page_references_images():
    html = web.page()[0].decode()
    for name in IMAGES:
        assert f"./static/{name}" in html, name
    assert 'href="./static/ATTRIBUTION.md"' in html
    assert set(web.STATIC_FILES) == set(IMAGES) | {"ATTRIBUTION.md", "engine.js"}


def test_page_csp_allows_local_images_only(base_url):
    _, headers, _ = request(base_url + "/")
    csp = headers["Content-Security-Policy"]
    assert "img-src 'self' data:" in csp and "http" not in csp


def test_pyproject_packages_static_files():
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r"\[tool\.setuptools\.package-data\]\s*stormsim\s*=\s*\[([^\]]*)\]", text)
    assert match, "package-data for stormsim not found"
    patterns = re.findall(r'"([^"]+)"', match.group(1))
    static_dir = Path(web.__file__).resolve().parent / "static"
    for name in list(web.STATIC_FILES) + ["index.html"]:
        assert (static_dir / name).is_file(), name
        assert any(Path("static", name).match(p) for p in patterns), name


def test_method_not_allowed(base_url):
    status, data = get_json(base_url + "/api/health", method="DELETE")
    assert_friendly_error(status, data, 405)


def test_unexpected_failure_is_generic_500(base_url, monkeypatch):
    def boom(params):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr(web, "compare_payload", boom)
    status, data = get_json(base_url + "/api/compare", {})
    assert_friendly_error(status, data, 500)
    assert "secret" not in data["error"]


# ------------------------------------------------------------------ CLI
def test_cli_parser_accepts_web():
    args = build_parser().parse_args(["web"])
    assert (args.command, args.host, args.port, args.no_browser) == ("web", "127.0.0.1", 8789, False)
    args = build_parser().parse_args(["web", "--host", "0.0.0.0", "--port", "9000", "--no-browser"])
    assert (args.host, args.port, args.no_browser) == ("0.0.0.0", 9000, True)


@pytest.mark.parametrize("port", ["-1", "70000", "abc"])
def test_cli_rejects_bad_port(port, capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["web", "--port", port])


def test_serve_reports_port_in_use(capsys):
    blocker = web.make_server("127.0.0.1", 0)
    try:
        port = blocker.server_address[1]
        assert web.serve("127.0.0.1", port, open_browser=False) == 1
    finally:
        blocker.server_close()
    assert "already in use" in capsys.readouterr().err


def test_display_detection_respects_ssh(monkeypatch):
    monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 5 6.7.8.9 22")
    assert web._display_plausible() is False


def test_friendly_duration_text():
    assert web._hours_text(None) == "Not within 14 days"
    assert web._hours_text(0.5) == "30 minutes"
    assert web._hours_text(5.17) == "5.2 hours"
    assert web._hours_text(72) == "3.0 days (72 hours)"
