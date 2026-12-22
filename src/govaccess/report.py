"""Turn scan results into the dataset (JSON, CSV) and a static website with the ranking."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from .scanner import IMPACT_WEIGHT, WCAG_TAGS, Result


def ranked(results: list[Result]) -> list[Result]:
    return sorted((r for r in results if r.ok), key=lambda r: (r.score, r.elements, r.iso))


def save_scan(results: list[Result], data_dir: str | Path, month: str, axe_version: str, merge: bool = False) -> Path:
    """Write the month's scan. With merge=True (a partial re-scan), replace only these countries' results."""
    data = Path(data_dir)
    (data / "scans").mkdir(parents=True, exist_ok=True)
    existing = data / "scans" / f"{month}.json"
    if merge and existing.exists():
        new = {r.iso for r in results}
        old = [Result.from_dict(d) for d in json.loads(existing.read_text("utf-8"))["results"] if d["iso"] not in new]
        results = old + list(results)
    doc = {"month": month, "axe_version": axe_version, "wcag_tags": WCAG_TAGS, "impact_weights": IMPACT_WEIGHT,
           "results": [r.to_dict() for r in sorted(results, key=lambda r: r.iso)]}
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    path = data / "scans" / f"{month}.json"
    path.write_text(text, "utf-8")
    (data / "latest.json").write_text(text, "utf-8")
    with (data / "ranking.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "iso", "country", "url", "final_url", "issue_score", "critical_rules", "serious_rules",
                    "moderate_rules", "minor_rules", "elements_affected", "failed_rules"])
        for i, r in enumerate(ranked(results), 1):
            b = r.by_impact()
            w.writerow([i, r.iso, r.country, r.url, r.final_url, r.score, b["critical"], b["serious"], b["moderate"],
                        b["minor"], r.elements, " ".join(v.rule for v in r.violations)])
    return path


def load_scans(data_dir: str | Path) -> list[dict]:
    return [json.loads(p.read_text("utf-8")) for p in sorted((Path(data_dir) / "scans").glob("*.json"))]


def build_site(data_dir: str | Path = "data", out_dir: str | Path = "site") -> Path:
    data, out = Path(data_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    scans = load_scans(data)
    if not scans:
        raise FileNotFoundError(f"no scans in {data / 'scans'}")
    latest = scans[-1]
    results = [Result.from_dict(d) for d in latest["results"]]
    previous = {d["iso"]: d for d in scans[-2]["results"]} if len(scans) > 1 else {}
    for name in ("latest.json", "ranking.csv"):
        (out / name).write_bytes((data / name).read_bytes())
    (out / "index.html").write_text(_page(latest, results, previous), "utf-8")
    return out / "index.html"


def _trend(r: Result, previous: dict) -> str:
    p = previous.get(r.iso)
    if not p or not p.get("ok"):
        return ""
    diff = r.score - p.get("score", 0)
    if diff < 0:
        return f'<span class="up" title="better than last month">▲ {-diff}</span>'
    if diff > 0:
        return f'<span class="down" title="worse than last month">▼ {diff}</span>'
    return '<span class="same" title="same as last month">=</span>'


def _page(latest: dict, results: list[Result], previous: dict) -> str:
    e = html.escape
    ok = ranked(results)
    failed = sorted((r for r in results if not r.ok), key=lambda r: r.iso)
    clean = sum(1 for r in ok if r.score == 0)
    rule_counts: dict[str, list] = {}
    for r in ok:
        for v in r.violations:
            rule_counts.setdefault(v.rule, [0, v.help, v.help_url])[0] += 1
    common = sorted(rule_counts.items(), key=lambda kv: -kv[1][0])[:8]
    rows = []
    for i, r in enumerate(ok, 1):
        b = r.by_impact()
        details = "".join(f'<li><b>{e(v.impact)}</b> · <a href="{e(v.help_url)}">{e(v.help)}</a> '
                          f'<small>({v.elements} element{"s" if v.elements != 1 else ""})</small></li>'
                          for v in r.violations) or "<li>No automated failures found.</li>"
        rows.append(f"""<tr><td>{i}</td><td><details><summary>{e(r.country)}</summary>
<p><a href="{e(r.final_url or r.url)}" rel="noopener">{e(r.final_url or r.url)}</a>{'' if r.https else ' · <b>no HTTPS</b>'}
{' · page language: ' + e(r.lang) if r.lang else ' · <b>no page language set</b>'}</p><ul>{details}</ul></details></td>
<td class="n">{r.score}</td><td class="n">{b['critical']}</td><td class="n">{b['serious']}</td><td class="n">{b['moderate'] + b['minor']}</td>
<td class="n">{r.elements}</td><td>{_trend(r, previous)}</td></tr>""")
    common_html = "".join(f'<li><a href="{e(u)}">{e(h)}</a>: {n} of {len(ok)} sites</li>' for _, (n, h, u) in common)
    by_reason: dict[str, list[Result]] = {}
    for r in failed:
        by_reason.setdefault(r.failure or "the site could not be reached", []).append(r)
    failed_html = "".join(
        f"<li><b>{e(reason.capitalize())}</b> ({len(rs)}): "
        + ", ".join(f'<a href="{e(r.url)}" title="{e(r.error)}">{e(r.country)}</a>' for r in rs) + "</li>"
        for reason, rs in sorted(by_reason.items(), key=lambda kv: -len(kv[1])))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gov Accessibility Index · {e(latest['month'])}</title>
<meta name="description" content="Monthly automated accessibility check of every country's national government website.">
<style>
:root{{--ink:#15202b;--muted:#5d6874;--line:#dfe4e9;--bg:#f8fafb;--a:#1d5fbf;--good:#1a7f4b;--bad:#b3261e}}
*{{box-sizing:border-box}}body{{margin:0;font:16px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}}
main{{max-width:1050px;margin:0 auto;padding:32px 18px 60px}}h1{{margin:0 0 6px;font-size:2rem}}a{{color:var(--a)}}
.lead{{color:var(--muted);max-width:780px}}.stats{{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}}
.stat{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 16px;min-width:160px}}
.stat b{{display:block;font-size:1.8rem}}table{{width:100%;border-collapse:collapse;background:#fff;font-size:.93rem}}
th,td{{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}th{{font-size:.8rem;color:var(--muted)}}
td.n{{text-align:right;font-variant-numeric:tabular-nums}}summary{{cursor:pointer;font-weight:600}}details ul{{margin:6px 0;padding-left:18px;font-size:.88rem}}
.up{{color:var(--good)}}.down{{color:var(--bad)}}.same{{color:var(--muted)}}.note{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:12px 16px;font-size:.92rem}}
footer{{color:var(--muted);font-size:.85rem;margin-top:30px}}
</style></head><body><main>
<h1>Gov Accessibility Index</h1>
<p class="lead">Every month, the home page of each country's national government website is checked with automated
accessibility tests (axe-core {e(latest['axe_version'])}, WCAG 2.0, 2.1 and 2.2 levels A and AA). Lower issue score is better.</p>
<div class="stats"><div class="stat"><b>{len(ok)}</b>sites checked in {e(latest['month'])}</div>
<div class="stat"><b>{clean}</b>with no automated failures</div><div class="stat"><b>{len(failed)}</b>could not be checked</div></div>
<div class="note"><b>Read this first.</b> Automated tests find only part of the barriers disabled people meet; a score of 0 does not mean a site
is accessible, and the index makes no claim about conformance with any law or standard. It checks one page per country,
the home page, as a first-time visitor sees it. Issue score = each failed rule weighted by impact (critical 10, serious 5, moderate 2, minor 1).</div>
<h2>Most common failures</h2><ul>{common_html}</ul>
<h2>Ranking</h2>
<table><thead><tr><th>#</th><th>Country (click for details)</th><th>Issue score</th><th>Critical rules</th><th>Serious rules</th>
<th>Other rules</th><th>Elements affected</th><th>vs last month</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
{'<h2>Not checked this month</h2><p>Sites that refused automated access or asked robots not to load the page were left alone; nothing was retried around a refusal.</p><ul>' + failed_html + '</ul>' if failed else ''}
<footer><p>Which website is checked for each country is chosen from Wikidata by published rules; see
<a href="https://github.com/aryan17o6/govaccess/blob/main/data/portals.csv">portals.csv</a>. Corrections are welcome.
The scanner obeys robots.txt, loads one page per site, and does not click, type or submit anything.</p>
<p>Data: <a href="ranking.csv">ranking.csv</a> · <a href="latest.json">latest.json</a> ·
<a href="https://github.com/aryan17o6/govaccess">code and method</a>. An independent project, not affiliated with any government.</p></footer>
</main></body></html>
"""
