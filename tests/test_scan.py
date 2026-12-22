import csv
import json
from pathlib import Path

import pytest

from govaccess.cli import main
from govaccess.report import build_site, ranked, save_scan
from govaccess.scanner import Result, Violation, find_axe, scan

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture(scope="module")
def axe():
    try:
        return find_axe()
    except FileNotFoundError:
        pytest.skip("axe-core not installed (npm install axe-core)")


def portals(site_url):
    return [{"iso": "AA", "country": "Goodland", "url": site_url("good.html")},
            {"iso": "BB", "country": "Badland", "url": site_url("bad.html")},
            {"iso": "CC", "country": "Privateland", "url": site_url("private/page.html")},
            {"iso": "DD", "country": "Nowhere", "url": site_url("missing.html")},
            {"iso": "EE", "country": "Strictland", "url": site_url("csp.html")},
            {"iso": "GG", "country": "Challengeland", "url": site_url("challenge.html")},
            {"iso": "HH", "country": "Componentland", "url": site_url("shadow.html")}]


@pytest.fixture(scope="module")
def results(site_url, axe):
    return {r.iso: r for r in scan(portals(site_url), axe, concurrency=2, timeout=20, log=lambda *_: None)}


def test_accessible_page_scores_better(results):
    good, bad = results["AA"], results["BB"]
    assert good.ok and bad.ok
    assert good.score < bad.score
    assert good.lang == "en" and bad.lang == ""
    rules = {v.rule for v in bad.violations}
    assert {"image-alt", "html-has-lang", "label", "button-name"} <= rules
    assert bad.by_impact()["critical"] >= 2


def test_strict_content_security_policy_is_handled(results):
    r = results["EE"]
    assert r.ok, r.error
    assert "image-alt" in {v.rule for v in r.violations}


def test_outdated_deep_link_falls_back_to_home(site_url, axe):
    from govaccess.scanner import candidates

    url = site_url("old/deep/page.html")
    root = url.split("/old")[0] + "/"
    assert candidates({"url": url, "alternate": "https://example.org"}) == [
        url, root, url.replace("http://", "https://"), "https://example.org"]
    assert candidates({"url": "https://a.gov/", "alternate": "https://a.gov"}) == ["https://a.gov/"]
    r = scan([{"iso": "FF", "country": "Movedland", "url": url}], axe, timeout=20, log=lambda *_: None)[0]
    assert r.ok and r.tried == [url, root]


def test_failures_get_plain_categories():
    def f(err):
        return Result(iso="X", country="X", url="u", scanned_at="t", error=err).failure
    assert f("HTTP 403") == "the site refused automated access"
    assert "domain not found" in f("Error: Page.goto: net::ERR_NAME_NOT_RESOLVED at x")
    assert "certificate" in f("Error: Page.goto: net::ERR_CERT_COMMON_NAME_INVALID")
    assert "robots.txt" in f("robots.txt does not allow this page; not scanned")


def test_refusal_is_not_worked_around(tmp_path):
    from govaccess.scanner import _TRY_NEXT
    assert not any(k in "HTTP 403" for k in _TRY_NEXT) and not any(k in "robots.txt" for k in _TRY_NEXT)


def test_bot_check_page_is_not_ranked(results):
    g = results["GG"]
    assert not g.ok and "bot check" in g.failure


def test_text_inside_web_components_counts(results):
    assert results["HH"].ok, results["HH"].error


def test_interstitial_rules():
    from govaccess.scanner import interstitial
    assert interstitial("Challenge Validation", 5000) and interstitial("Údržba systému", 900)
    assert interstitial("Home", 40) and interstitial("GOV.PH — Opening soon", 900)
    assert not interstitial("GOV.UK - The best place to find government services", 3000)


def test_robots_txt_is_obeyed(results):
    assert not results["CC"].ok and "robots.txt" in results["CC"].error


def test_missing_page_falls_back_to_home_page(results):
    dd = results["DD"]
    assert dd.ok and len(dd.tried) == 2 and dd.tried[1].endswith("/")


def test_ranking_and_outputs(results, tmp_path):
    ok = ranked(list(results.values()))
    assert [r.iso for r in ok][0] == "AA" and set(r.iso for r in ok) == {"AA", "BB", "DD", "EE", "HH"}
    save_scan(list(results.values()), tmp_path, "2026-12", "4.x")
    rows = list(csv.DictReader((tmp_path / "ranking.csv").open(encoding="utf-8")))
    assert rows[0]["iso"] == "AA" and rows[0]["rank"] == "1" and len(rows) == 5
    latest = json.loads((tmp_path / "latest.json").read_text("utf-8"))
    assert len(latest["results"]) == 7 and latest["month"] == "2026-12"
    page = build_site(tmp_path, tmp_path / "site").read_text("utf-8")
    assert "Badland" in page and "Not checked this month" in page and "Read this first" in page


def test_trend_against_last_month(tmp_path):
    def res(score_rules):
        return [Result(iso="AA", country="A", url="u", scanned_at="t", ok=True,
                       violations=[Violation(f"r{i}", "serious", "h", "u", 1, []) for i in range(score_rules)])]
    save_scan(res(3), tmp_path, "2026-11", "4.x")
    save_scan(res(1), tmp_path, "2026-12", "4.x")
    page = build_site(tmp_path, tmp_path / "site").read_text("utf-8")
    assert "▲ 10" in page  # two serious rules fixed


def test_partial_rescan_merges(tmp_path):
    def r(iso, n):
        return Result(iso=iso, country=iso, url="u", scanned_at="t", ok=True,
                      violations=[Violation(f"r{i}", "minor", "h", "u", 1, []) for i in range(n)])
    save_scan([r("AA", 3), r("BB", 3)], tmp_path, "2026-12", "4.x")
    save_scan([r("BB", 0)], tmp_path, "2026-12", "4.x", merge=True)
    latest = {d["iso"]: d["score"] for d in json.loads((tmp_path / "latest.json").read_text("utf-8"))["results"]}
    assert latest == {"AA": 3, "BB": 0}


def test_result_roundtrip():
    r = Result(iso="AA", country="A", url="u", scanned_at="t", ok=True,
               violations=[Violation("image-alt", "critical", "h", "u", 2, ["wcag2a"])])
    back = Result.from_dict(json.loads(json.dumps(r.to_dict())))
    assert back.score == r.score == 10 and back.elements == 2


def test_cli_scan_and_rank(site_url, axe, tmp_path, capsys):
    p = tmp_path / "portals.csv"
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["iso", "country", "url"])
        w.writeheader()
        w.writerows(portals(site_url)[:2])
    assert main(["scan", "--portals", str(p), "--data", str(tmp_path), "--month", "2026-12"]) == 0
    assert main(["rank", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1. Goodland" in out and "2. Badland" in out
    assert main(["scan", "--portals", str(p), "--only", "ZZ", "--data", str(tmp_path)]) == 2


def test_portal_list_is_well_formed():
    root = Path(__file__).resolve().parent.parent
    rows = list(csv.DictReader((root / "data" / "portals.csv").open(encoding="utf-8")))
    assert len(rows) > 150
    isos = [r["iso"] for r in rows]
    assert len(isos) == len(set(isos))
    assert all(r["url"].startswith(("http://", "https://")) and r["reason"] for r in rows)
    assert not any("travel" in r["url"] or "archive.org" in r["url"] for r in rows)
