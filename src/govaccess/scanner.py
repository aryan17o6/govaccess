"""Load each government home page in headless Chromium and run the axe-core accessibility checks on it.

One page per country, robots.txt obeyed, a few pages at a time. Nothing is clicked, typed or submitted.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import shutil
import urllib.request
import urllib.robotparser
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__

UA_TOKEN = f"govaccess/{__version__} (+https://github.com/aryan17o6/govaccess)"
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
IMPACT_WEIGHT = {"critical": 10, "serious": 5, "moderate": 2, "minor": 1}


@dataclass
class Violation:
    rule: str
    impact: str
    help: str
    help_url: str
    elements: int
    wcag: list[str]


@dataclass
class Result:
    iso: str
    country: str
    url: str
    scanned_at: str
    ok: bool = False
    error: str = ""
    final_url: str = ""
    status: int = 0
    title: str = ""
    lang: str = ""
    https: bool = False
    violations: list[Violation] = field(default_factory=list)
    passes: int = 0
    incomplete: int = 0

    @property
    def score(self) -> int:
        """Issue score: each failed rule weighted by impact. Lower is better. 0 = no automated failures."""
        return sum(IMPACT_WEIGHT.get(v.impact, 1) for v in self.violations)

    @property
    def elements(self) -> int:
        return sum(v.elements for v in self.violations)

    def by_impact(self) -> dict[str, int]:
        out = {k: 0 for k in IMPACT_WEIGHT}
        for v in self.violations:
            out[v.impact] = out.get(v.impact, 0) + 1
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(score=self.score, elements=self.elements, by_impact=self.by_impact())
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Result:
        vs = [Violation(**v) for v in d.get("violations", [])]
        keep = {k: d[k] for k in ("iso", "country", "url", "scanned_at", "ok", "error", "final_url", "status",
                                  "title", "lang", "https", "passes", "incomplete") if k in d}
        return cls(violations=vs, **keep)


def find_axe(explicit: str | None = None) -> Path:
    candidates = [explicit, os.environ.get("GOVACCESS_AXE"), "node_modules/axe-core/axe.min.js",
                  str(Path(__file__).resolve().parents[2] / "node_modules/axe-core/axe.min.js")]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    raise FileNotFoundError("axe-core not found. Run `npm install axe-core` in this folder, "
                            "or pass --axe /path/to/axe.min.js (or set GOVACCESS_AXE).")


def robots_allows(url: str, timeout: float = 15) -> bool:
    parts = urlsplit(url)
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(f"{parts.scheme}://{parts.netloc}/robots.txt")
    try:
        req = urllib.request.Request(rp.url, headers={"User-Agent": UA_TOKEN})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            rp.parse(r.read().decode("utf-8", "replace").splitlines())
    except Exception:  # noqa: BLE001 - no readable robots.txt means no rules
        return True
    return rp.can_fetch("govaccess", url)


async def _launch(pw):
    try:
        return await pw.chromium.launch(headless=True)
    except Exception:  # noqa: BLE001 - bundled Chromium missing: try a system Chrome
        exe = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not exe:
            raise
        return await pw.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox"])


async def _scan_one(browser, axe_js: str, portal: dict, timeout_ms: int, check_robots: bool) -> Result:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    res = Result(iso=portal["iso"], country=portal["country"], url=portal["url"], scanned_at=now)
    if check_robots and not await asyncio.to_thread(robots_allows, portal["url"]):
        res.error = "robots.txt does not allow this page; not scanned"
        return res
    ua = (f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
          f"Chrome/{browser.version} Safari/537.36 {UA_TOKEN}")
    ctx = await browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900}, user_agent=ua,
                                    bypass_csp=True)  # many government sites block injected scripts
    page = await ctx.new_page()
    try:
        resp = await page.goto(portal["url"], wait_until="load", timeout=timeout_ms)
        await page.wait_for_timeout(2500)
        res.status = resp.status if resp else 0
        res.final_url = page.url
        res.https = page.url.startswith("https://")
        if res.status >= 400:
            res.error = f"HTTP {res.status}"
            return res
        res.title = (await page.title())[:200]
        res.lang = (await page.evaluate("document.documentElement.getAttribute('lang') || ''"))[:20]
        await page.add_script_tag(content=axe_js)
        out = await page.evaluate(
            """async (tags) => {
                const r = await axe.run(document, {runOnly: {type: 'tag', values: tags},
                                                    resultTypes: ['violations']});
                return {violations: r.violations.map(v => ({rule: v.id, impact: v.impact || 'minor', help: v.help,
                          help_url: v.helpUrl, elements: v.nodes.length,
                          wcag: v.tags.filter(t => /^wcag\\d/.test(t))})),
                        passes: r.passes.length, incomplete: r.incomplete.length};
            }""",
            WCAG_TAGS,
        )
        res.violations = sorted((Violation(**v) for v in out["violations"]),
                                key=lambda v: (-IMPACT_WEIGHT.get(v.impact, 1), v.rule))
        res.passes, res.incomplete = out["passes"], out["incomplete"]
        res.ok = True
    except Exception as e:  # noqa: BLE001 - one broken site must not stop the run
        res.error = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
    finally:
        await ctx.close()
    return res


async def scan_all(portals: list[dict], axe_path: Path, concurrency: int = 4, timeout: float = 45,
                   check_robots: bool = True, log=print) -> list[Result]:
    from playwright.async_api import async_playwright

    axe_js = axe_path.read_text("utf-8")
    sem = asyncio.Semaphore(concurrency)
    async with async_playwright() as pw:
        browser = await _launch(pw)

        async def one(p):
            async with sem:
                r = await _scan_one(browser, axe_js, p, int(timeout * 1000), check_robots)
                log(f"{r.iso} {'ok' if r.ok else 'FAILED'} {r.score if r.ok else r.error}")
                return r

        try:
            results = await asyncio.gather(*(one(p) for p in portals))
        finally:
            await browser.close()
    return sorted(results, key=lambda r: r.iso)


def scan(portals: list[dict], axe_path: Path, **kw) -> list[Result]:
    return asyncio.run(scan_all(portals, axe_path, **kw))
