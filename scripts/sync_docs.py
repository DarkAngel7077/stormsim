#!/usr/bin/env python3
"""Copy the web page into ``docs/`` for GitHub Pages, or check that it is in sync.

GitHub Pages publishes this repository's ``docs/`` folder (main branch) at
https://darkangel7077.github.io/stormsim/. The published page is the very same
``src/stormsim/static/index.html`` that ``stormsim web`` serves; with no server
behind it, the page falls back to ``static/engine.js`` (the in-browser engine).

Usage (standard library only)::

    python scripts/sync_docs.py          # copy src/stormsim/static/* -> docs/
    python scripts/sync_docs.py --check  # exit 1 if docs/ is missing or stale

Other files in ``docs/`` (ARCHITECTURE.md, sample-benchmark.txt) are left alone.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "stormsim" / "static"
DOCS = ROOT / "docs"

#: source file (in src/stormsim/static) -> published path (in docs/)
FILES: dict[str, str] = {
    "index.html": "index.html",
    "engine.js": "static/engine.js",
    "hero-linecrew.jpg": "static/hero-linecrew.jpg",
    "bg-powerlines.jpg": "static/bg-powerlines.jpg",
    "calc-lineman.jpg": "static/calc-lineman.jpg",
    "ATTRIBUTION.md": "static/ATTRIBUTION.md",
}
#: Tells GitHub Pages to serve the files as-is (no Jekyll processing).
NOJEKYLL = ".nojekyll"


def problems() -> list[str]:
    """Every way docs/ differs from src/stormsim/static (empty list = in sync)."""
    found = []
    for src_name, dest_name in FILES.items():
        src, dest = STATIC / src_name, DOCS / dest_name
        if not dest.is_file():
            found.append(f"missing: docs/{dest_name}")
        elif dest.read_bytes() != src.read_bytes():
            found.append(f"out of date: docs/{dest_name} (differs from src/stormsim/static/{src_name})")
    if not (DOCS / NOJEKYLL).is_file():
        found.append(f"missing: docs/{NOJEKYLL}")
    return found


def sync() -> list[str]:
    """Copy every page file into docs/; return the published paths that changed."""
    changed = []
    for src_name, dest_name in FILES.items():
        src, dest = STATIC / src_name, DOCS / dest_name
        if dest.is_file() and dest.read_bytes() == src.read_bytes():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        changed.append(f"docs/{dest_name}")
    marker = DOCS / NOJEKYLL
    if not marker.is_file():
        marker.write_bytes(b"")
        changed.append(f"docs/{NOJEKYLL}")
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only verify; exit 1 if docs/ is out of sync")
    args = parser.parse_args(argv)
    if args.check:
        found = problems()
        for line in found:
            print(line, file=sys.stderr)
        if found:
            print("Run: python scripts/sync_docs.py", file=sys.stderr)
            return 1
        print("docs/ is in sync with src/stormsim/static/")
        return 0
    changed = sync()
    print("\n".join(f"updated {c}" for c in changed) if changed else "docs/ already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
