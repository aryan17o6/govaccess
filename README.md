# Gov Accessibility Index

**A monthly, open, automated accessibility check of every country's national government website.**

**Website: https://aryan17o6.github.io/govaccess/**

Government websites are where people pay taxes, apply for benefits and find out their rights. For the more than a billion people with a disability, an inaccessible government site can mean no access at all. Studies of government website accessibility usually cover one country or one year. This index checks **177 countries every month**, with the same tool and the same rules, and publishes everything: the ranking, every failed rule, and the code.

[![CI](https://github.com/aryan17o6/govaccess/actions/workflows/ci.yml/badge.svg)](https://github.com/aryan17o6/govaccess/actions/workflows/ci.yml)
[![Monthly scan](https://github.com/aryan17o6/govaccess/actions/workflows/monthly.yml/badge.svg)](https://github.com/aryan17o6/govaccess/actions/workflows/monthly.yml)

## Read this first

* **Automated tests find only some barriers.** A score of 0 does not mean a site is accessible. Keyboard use, screen-reader flow, plain language and many other things need people to test them.
* **One page per country.** The index checks the home page of one national government website, as a first-time visitor sees it in English-locale desktop Chrome.
* **No conformance claims.** The index does not say any site meets or fails a law or standard. It reports what [axe-core](https://github.com/dequelabs/axe-core) found.

## How it works

1. **Which site.** [`data/portals.csv`](data/portals.csv) lists one website per country, chosen from Wikidata by the rules in [`scripts/make_portals.py`](scripts/make_portals.py): the country's official website if it is a government domain, otherwise the government's official website, never a tourism, archive or news site. Every row says why it was chosen. Countries without a usable site are in [`data/no_portal.csv`](data/no_portal.csv). **Corrections are welcome**; please open an issue with an official source.
2. **The check.** Headless Chromium loads the page, waits for it to settle, and runs axe-core with the WCAG 2.0, 2.1 and 2.2 level A and AA rules. Nothing is clicked, typed or submitted.
3. **The score.** Each failed rule counts once, weighted by axe-core's impact: critical 10, serious 5, moderate 2, minor 1. **Lower is better.** Ties are broken by the number of page elements affected.
4. **Politeness.** robots.txt is obeyed. Each site gets one page load a month. Requests say who is asking: `govaccess/<version> (+https://github.com/aryan17o6/govaccess)`.
5. **Refusals are respected.** A site that answers 401, 403 or 429, or whose robots.txt disallows the page, is listed as "refused automated access" and left alone. It is never retried with another identity or from another address.
6. **Stand-in pages are not ranked.** If a site shows a bot check, CAPTCHA, maintenance or error screen instead of its home page (or a page with almost no text), the country is listed as not checked. Bot checks are never solved or bypassed.
7. **Outdated addresses.** Wikidata links are sometimes old. If an address no longer exists (domain not found, 404, connection refused, invalid certificate or time-out), the scanner tries the site's home page, then the same address over HTTPS, then the other official address Wikidata lists, and records every address it tried. Sites that still cannot be checked are listed with the reason, such as an invalid HTTPS certificate, which is useful to know in itself.

## Data

| File | What it is |
|---|---|
| [`data/ranking.csv`](data/ranking.csv) | Latest ranking: score, failed rules by impact, elements affected |
| [`data/latest.json`](data/latest.json) | Latest full results, every failed rule with its WCAG references |
| [`data/scans/`](data/scans) | One file per month, so changes can be tracked over time |
| [`data/portals.csv`](data/portals.csv) | The website checked for each country, and why |

The website (GitHub Pages) shows the ranking, each country's failed rules with links to how to fix them, and the change since last month.

## Run it yourself

```console
git clone https://github.com/aryan17o6/govaccess && cd govaccess
npm install                      # axe-core, pinned in package.json
pip install -e .
playwright install chromium
govaccess scan --only IN,GB,US   # a few countries
govaccess scan                   # all 177 (about 30-60 minutes)
govaccess rank                   # print the ranking
govaccess site                   # build the website into ./site
```

## For governments

If your country's site is listed and you want to know what to fix, open your country in the ranking: every failed rule links to Deque's explanation of the problem and how to fix it. If the wrong website is listed for your country, open an issue and it will be corrected for the next month.

## Independence

An independent project, not affiliated with any government, the W3C or Deque. axe-core is © Deque Systems, MPL-2.0, and is installed from npm, not redistributed here.

## Licence

Code: MIT. Results data: CC BY 4.0.
