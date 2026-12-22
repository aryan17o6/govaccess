"""Choose one government website per country from the Wikidata snapshot, with every choice explained.

Input:  data/wikidata_snapshot.tsv  (official website of each sovereign state, and of its government,
        from Wikidata; refresh with scripts/wikidata.sparql)
Output: data/portals.csv  (the list that is scanned)
        data/no_portal.csv (countries with no usable government website in Wikidata yet)

Rules, in order:
1. A manual override, if listed below with its reason.
2. The country's official website, if its address looks like a government site.
3. The government's official website, if its address looks like a government site.
4. The country's official website, unless it is a tourism, archive or news site.
5. The government's official website, on the same condition.
Anything else is left out and listed in no_portal.csv, so a wrong site is never scanned and ranked.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent

GOVISH = re.compile(
    r"(^|[.\-])(gov|gob|gouv|govt|gub|go|gv|admin|government|governo|govern|gouvernement|regierung|regering|"
    r"regjeringen|vlada|kormany|valitsus|valtioneuvosto|stjornarradid|egov|e-gov|presidencia|presidence|"
    r"presidency|president|statehouse|primature|diwan|cabinet|kantei|zasag|lrv|srbija|rijksoverheid|"
    r"oesterreich|public|bund)([.\-]|$)"
    r"|^(www\.)?(belgium\.be|canada\.ca|e-albania\.al|bahrain\.bh|oman\.om|u\.ae|e\.gov\.kw)$"
)
REJECT = re.compile(r"travel|tourism|visit|archive\.org|press|^demo\.|dominicanrepublic\.com|australia\.com|"
                    r"czechia\.eu|korea\.net|sweden\.se|finland\.fi|iceland\.is|italia\.it|ireland\.ie|"
                    r"ukraine\.ua|belarus\.by|liechtenstein\.li|lietuva\.lt|noreg\.no")

# Wikidata values that are outdated, a sub-page or a foreign-language mirror. Each override says why.
OVERRIDES = {
    "MX": ("https://www.gob.mx/", "Wikidata lists an old English presidency site; gob.mx is the national portal (Wikidata government site)"),
    "IN": ("https://www.india.gov.in/", "Wikidata value uses http; same site over https"),
    "JO": ("https://jordan.gov.jo/", "Wikidata value is a deep portal link with a fragment"),
    "CN": ("https://www.gov.cn/", "Wikidata government value is a Traditional-Chinese mirror"),
    "CA": ("https://www.canada.ca/en.html", "English home page of the same portal"),
    "PL": ("https://www.gov.pl/", "Wikidata value is the Council of Ministers sub-page of gov.pl"),
    "IL": ("https://www.gov.il/en", "Wikidata country value is the French version of the same portal"),
    "MY": ("https://www.malaysia.gov.my/", "Wikidata lists a tourism site and a Cabinet Division sub-page; malaysia.gov.my is the national portal"),
}


# Countries left out even though Wikidata has a value, with the reason.
EXCLUDE = {
    "KP": "Wikidata value is a state news site, not a government portal",
}


def host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def looks_gov(url: str) -> bool:
    return bool(url) and bool(GOVISH.search(host(url))) and not REJECT.search(host(url))


def rejected(url: str) -> bool:
    return not url or bool(REJECT.search(host(url) + urlsplit(url).path.lower()))


def choose(iso: str, country_site: str, gov_site: str) -> tuple[str, str, str] | None:
    if iso in EXCLUDE:
        return None
    if iso in OVERRIDES:
        url, why = OVERRIDES[iso]
        return url, "override", why
    if looks_gov(country_site):
        return country_site, "wikidata:country", "official website of the country (P856)"
    if looks_gov(gov_site):
        return gov_site, "wikidata:government", "official website of the government (P208 → P856)"
    if not rejected(country_site):
        return country_site, "wikidata:country", "official website of the country (P856); not a gov domain"
    if not rejected(gov_site):
        return gov_site, "wikidata:government", "official website of the government (P208 → P856); not a gov domain"
    return None


def main() -> int:
    rows = list(csv.DictReader((ROOT / "data" / "wikidata_snapshot.tsv").open(encoding="utf-8"), delimiter="\t"))
    chosen, missing = [], []
    for r in rows:
        pick = choose(r["iso"], r["country_site"].strip(), r["government_site"].strip())
        if pick:
            url, src, why = pick
            alts = [u for u in (r["country_site"].strip(), r["government_site"].strip())
                    if u and u.rstrip("/") != url.rstrip("/") and not rejected(u)]
            chosen.append({"iso": r["iso"], "country": r["country"], "url": url, "chosen_from": src, "reason": why,
                           "alternate": alts[0] if alts else ""})
        else:
            missing.append({"iso": r["iso"], "country": r["country"],
                            "wikidata_values": " | ".join(x for x in (r["country_site"], r["government_site"]) if x),
                            "reason": EXCLUDE.get(r["iso"], "no government website in Wikidata, or only tourism/archive/news sites")})
    with (ROOT / "data" / "portals.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["iso", "country", "url", "chosen_from", "reason", "alternate"])
        w.writeheader()
        w.writerows(chosen)
    with (ROOT / "data" / "no_portal.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["iso", "country", "wikidata_values", "reason"])
        w.writeheader()
        w.writerows(missing)
    print(f"{len(chosen)} countries with a government website, {len(missing)} without", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
