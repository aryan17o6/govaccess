"""Command line: govaccess scan | site | rank."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

from . import __version__
from .report import build_site, ranked, save_scan
from .scanner import Result, find_axe, scan


def load_portals(path: str | Path, only: list[str] | None = None) -> list[dict]:
    rows = list(csv.DictReader(Path(path).open(encoding="utf-8")))
    if only:
        wanted = {x.upper() for x in only}
        rows = [r for r in rows if r["iso"].upper() in wanted]
    return rows


def axe_version(path: Path) -> str:
    m = re.search(r"axe v([\d.]+)", path.read_text("utf-8")[:400])
    return m.group(1) if m else "unknown"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="govaccess", description="Monthly accessibility check of national government websites.")
    p.add_argument("--version", action="version", version=f"govaccess {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="check the government home pages and save the results")
    s.add_argument("--portals", default="data/portals.csv")
    s.add_argument("--data", default="data")
    s.add_argument("--only", help="comma-separated ISO codes, e.g. IN,GB,US")
    s.add_argument("--month", default=dt.date.today().strftime("%Y-%m"))
    s.add_argument("--concurrency", type=int, default=4)
    s.add_argument("--timeout", type=float, default=45, help="seconds per page (default 45)")
    s.add_argument("--axe", help="path to axe.min.js (default: node_modules/axe-core/axe.min.js)")
    s.add_argument("--ignore-robots", action="store_true", help=argparse.SUPPRESS)  # tests only

    w = sub.add_parser("site", help="build the website from saved scans")
    w.add_argument("--data", default="data")
    w.add_argument("--out", default="site")

    r = sub.add_parser("rank", help="print the latest ranking")
    r.add_argument("--data", default="data")
    r.add_argument("--top", type=int, default=20)

    a = p.parse_args(argv)
    try:
        if a.cmd == "scan":
            axe = find_axe(a.axe)
            portals = load_portals(a.portals, a.only.split(",") if a.only else None)
            if not portals:
                print("no portals selected", file=sys.stderr)
                return 2
            results = scan(portals, axe, concurrency=a.concurrency, timeout=a.timeout,
                           check_robots=not a.ignore_robots, log=lambda m: print(m, flush=True))
            path = save_scan(results, a.data, a.month, axe_version(axe), merge=bool(a.only))
            ok = sum(1 for x in results if x.ok)
            print(f"{ok}/{len(results)} sites checked; saved {path}")
            return 0 if ok else 1
        if a.cmd == "site":
            print(build_site(a.data, a.out))
            return 0
        latest = json.loads((Path(a.data) / "latest.json").read_text("utf-8"))
        results = [Result.from_dict(d) for d in latest["results"]]
        print(f"Gov Accessibility Index {latest['month']} (lower is better)")
        for i, x in enumerate(ranked(results)[: a.top], 1):
            print(f"{i:>3}. {x.country:<32} {x.score:>4}  {x.final_url or x.url}")
        return 0
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
