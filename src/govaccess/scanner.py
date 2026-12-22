"""Load each government home page in headless Chromium and run the axe-core accessibility checks on it.

One page per country, robots.txt obeyed, a few pages at a time. Nothing is clicked, typed or submitted.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import re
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
    tried: list[str] = field(default_factory=list)

    @property
    def failure(self) -> str:
        """A plain-language category for a site that could not be checked."""
        e = self.error
        if self.ok or not e:
            return ""
        if e.startswith("interstitial"):
            return "the site showed a bot check, error or maintenance page instead of its home page"
        if "robots.txt" in e:
            return "robots.txt asks automated tools not to load this page"
        if e.startswith(("HTTP 401", "HTTP 403", "HTTP 429")):
            return "the site refused automated access"
        if "ERR_NAME_NOT_RESOLVED" in e:
            return "the web address no longer exists (domain not found)"
        if "ERR_CERT" in e or "SSL" in e:
            return "the site's HTTPS certificate is not valid"
        if "Timeout" in e or "ERR_TIMED_OUT" in e:
            return "the page did not finish loading in time"
        if e.startswith(("HTTP 404", "HTTP 410")):
            return "the page was not found"
        if e.startswith("HTTP 5"):
            return "the site returned a server error"
        return "the site could not be reached"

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
        d.update(score=self.score, elements=self.elements, by_impact=self.by_impact(), failure=self.failure)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Result:
        vs = [Violation(**v) for v in d.get("violations", [])]
        keep = {k: d[k] for k in ("iso", "country", "url", "scanned_at", "ok", "error", "final_url", "status",
                                  "title", "lang", "https", "passes", "incomplete", "tried") if k in d}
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


# Pages that stand in for the real home page: bot checks, maintenance and error screens. They are
# reported as "not checked" (and never solved or bypassed), so they cannot rank as accessible.
_INTERSTITIAL = re.compile(
    r"challenge|captcha|just a moment|attention required|are you (a )?human|verify(ing)? you|access denied|"
    r"request rejected|site (is )?offline|under maintenance|maintenance mode|temporarily unavailable|"
    r"údržba|wartung|mantenimiento|maintenance|service unavailable|forbidden|not found|404|503|"
    r"coming soon|opening soon|under construction",
    re.I,
)
MIN_TEXT = 200  # characters of visible text a real government home page has at the very least

# Visible text length, including text inside web components (shadow DOM), which innerText leaves out.
_TEXT_LEN_JS = """() => {
  const skip = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  let n = 0;
  const walk = (root) => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let node = w.currentNode; node; node = w.nextNode()) {
      if (node.nodeType === 3) {
        if (!skip.has(node.parentNode && node.parentNode.nodeName)) n += node.nodeValue.trim().length;
      } else if (node.shadowRoot) {
        walk(node.shadowRoot);
      }
    }
  };
  if (document.body) walk(document.body);
  return n;
}"""


def interstitial(title: str, text_len: int) -> bool:
    return bool(_INTERSTITIAL.search(title or "")) or text_len < MIN_TEXT


# Errors after which another address for the same government is worth trying. A refusal (403/429)
# or a robots.txt rule is respected and never worked around.
_TRY_NEXT = ("ERR_NAME_NOT_RESOLVED", "ERR_CONNECTION_REFUSED", "ERR_CONNECTION_RESET", "ERR_CERT",
             "HTTP 404", "HTTP 410", "ERR_TIMED_OUT", "Timeout")


def candidates(portal: dict) -> list[str]:
    url = portal["url"]
    parts = urlsplit(url)
    out = [url]
    if parts.path not in ("", "/"):
        out.append(f"{parts.scheme}://{parts.netloc}/")  # an outdated deep link: try the site's home page
    if parts.scheme == "http":
        out.append(url.replace("http://", "https://", 1))
    alt = (portal.get("alternate") or "").strip()
    if alt:
        out.append(alt)
    seen, uniq = set(), []
    for u in out:
        if u.rstrip("/") not in seen:
            seen.add(u.rstrip("/"))
            uniq.append(u)
    return uniq


async def _scan_one(browser, axe_js: str, portal: dict, timeout_ms: int, check_robots: bool) -> Result:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    res = Result(iso=portal["iso"], country=portal["country"], url=portal["url"], scanned_at=now)
    for url in candidates(portal):
        res.tried.append(url)
        res.error = ""
        await _scan_url(browser, axe_js, url, res, timeout_ms, check_robots)
        if res.ok or not any(k in res.error for k in _TRY_NEXT):
            break
    return res


async def _scan_url(browser, axe_js: str, url: str, res: Result, timeout_ms: int, check_robots: bool) -> None:
    if check_robots and not await asyncio.to_thread(robots_allows, url):
        res.error = "robots.txt does not allow this page; not scanned"
        return
    ua = (f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
          f"Chrome/{browser.version} Safari/537.36 {UA_TOKEN}")
    ctx = await browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900}, user_agent=ua,
                                    bypass_csp=True)  # many government sites block injected scripts
    page = await ctx.new_page()
    try:
        resp = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:  # slow sites: give images and scripts a little longer, but do not fail on it
            await page.wait_for_load_state("load", timeout=15000)
        except Exception:  # noqa: BLE001
            pass
        await page.wait_for_timeout(2500)
        res.status = resp.status if resp else 0
        res.final_url = page.url
        res.https = page.url.startswith("https://")
        if res.status >= 400:
            res.error = f"HTTP {res.status}"
            return
        res.title = (await page.title())[:200]
        res.lang = (await page.evaluate("document.documentElement.getAttribute('lang') || ''"))[:20]
        text_len = await page.evaluate(_TEXT_LEN_JS)
        if interstitial(res.title, text_len):
            res.error = f"interstitial page instead of the home page (title: {res.title[:60]!r}, {text_len} characters)"
            return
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


async def scan_all(portals: list[dict], axe_path: Path, concurrency: int = 4, timeout: float = 60,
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
