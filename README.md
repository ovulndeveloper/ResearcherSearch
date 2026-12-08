# Researcher

A local research bot that finds websites on the internet, stores them in a
database, extracts their taglines and automatically classifies + ranks them.
Built for cybersecurity research: forums, directories, shops, CTF platforms,
paste sites, docs, vendors and more.

The panel runs at `http://127.0.0.1:5000`.

## What it does

1. **Discover** — runs your keywords through 18 search engines
   (DuckDuckGo, Bing, Google, Yahoo, Yandex, Baidu, Mojeek, Seznam, Brave,
   Ecosia, Yep, Marginalia, SearXNG, Wiby, Search My Site, MWMBL, URLScan)
   and/or certificate transparency logs (crt.sh). Worldwide regions and any
   language. Blocked engines retry through the proxy pool automatically.
2. **Fetch** — downloads each page politely (robots.txt respected by default),
   follows redirects, retries, handles broken TLS.
3. **Extract** — title, tagline (og:description → meta description → hero
   paragraph), meta description, generator, language (auto-detected),
   country from TLD, IP.
4. **Classify** — rule-based classifier with URL/meta/body scopes and tech
   fingerprints (Discourse, XenForo, Shopify, WooCommerce, MediaWiki…).
5. **Rank** — 0–100 score that rewards the categories you care about
   (forums, directories, shops, CTF, paste) and penalizes blogs.
6. **Store** — SQLite database with full-text-ish search, filters, notes,
   manual category/rank overrides and CSV export.

## Quick start

```bat
run.bat
```

or manually:

```bat
python -m pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:5000>.

## Panel

| Tab | What you do there |
| --- | --- |
| **Dashboard** | totals, average rank, category distribution, languages, recent jobs |
| **Sites** | search + filter by category / language / status / viewed / min rank, sort, export CSV, open detail drawer |
| **Bookmarks** | save sites to revisit: add a URL or domain (optionally fetch + auto-classify), open or remove them |
| **Discover** | run search queries, choose engines and region, watch live job progress, add domains manually |
| **Engines** | check every engine at once, see per-engine found/saved totals, add proxies, test them, fetch free public proxies |
| **Categories** | see all categories with counts, add your own, remove auto-added ones |

Click any row in **Sites** to open the detail drawer: tagline, detection
signals (tech, cyber terms, forms, cart…), editable category, rank, tags and
notes.

The **Seen** box in every row tells you what you already checked:

- **blue** = viewed (you opened it)
- **red** = not viewed yet

Opening a site marks it viewed automatically, and the Sites filter can show
only viewed or only unviewed links. The ☆ button bookmarks a site; bookmarks
have their own tab where you can also add a new URL or domain and let the bot
fetch + auto-classify it.

Domains that a job discovered but did not have time to fetch stay in state
`new` and are picked up automatically by the next job.

### Deep search (many result pages)

In **Discover** tick **Deep search** and set **Pages per engine** (1–60).
For each engine the bot asks for page 1, 2, 3… and removes duplicates, so
50–60 pages can yield 500+ sites per engine. The other settings still apply:
**Results per query** is the size of one page and **Max sites per job** caps
how many are stored.

From the CLI:

```bat
python cli.py discover "cyber security forum" --engines bing seznam --limit 10 --pages 50 --max 1500
```

Start with 5–10 pages: engines rate-limit aggressive paging, and when an
engine is blocked the proxy pool and the fallback engine take over. Engines
driven by `ddgs` (DuckDuckGo, Bing, Google, Yahoo, Yandex, Mojeek) walk their
pages internally with one bigger request; the others are paged one by one.

### Only one domain or TLD

The **Only domains / TLDs** field keeps just the results you want:

```
.ir            → only Iranian domains
.com           → only .com
.cz, .sk       → Czech and Slovak
example.org    → example.org and every subdomain of it
```

It filters every engine result before anything is stored. Combine it with a
`site:` query for better coverage, e.g. `cyber security forum site:.ir`.
From the CLI:

```bat
python cli.py discover "cyber security forum site:.ir" --engines bing --domain .ir --pages 5
```

## CLI (headless)

```bat
:: search and fetch
python cli.py discover "cyber security forum,hacking shop,osint directory" --engines ddg bing --limit 15 --max 200

:: only collect domains, do not fetch pages yet
python cli.py discover "bug bounty platform" --engines bing --no-fetch

:: add your own list (file or text)
python cli.py add my-domains.txt

:: query the database
python cli.py list --category forum --min-rank 50
python cli.py list --language de --q security

:: retry failed sites
python cli.py rescan --status failed --limit 30

:: statistics
python cli.py stats

:: engine check: every engine once, saved to the database
python cli.py check-engines "cyber security forum" --limit 5
python cli.py engines

:: proxy pool
python cli.py proxies --add http://user:pass@1.2.3.4:8080
python cli.py proxies --check
python cli.py proxies --fetch --limit 100
python cli.py proxies
```

Use `--db path\to\file.db` to select another database.

## Proxies (why engines get blocked)

Public engines run bot protection: Baidu answers with a security-verification
page, Mojeek with a captcha, Ecosia/Yep with HTTP 403, Brave with 429, SearXNG
public instances with an Anubis browser check. The panel shows those as
`blocked` instead of pretending they returned zero results.

When an engine is blocked, the crawler retries it through the proxy pool
(round-robin; dead proxies get a cooldown and are removed after repeated
failures). Configure proxies in any of these ways:

```bat
:: 1) proxies.txt in the project folder (one per line)
notepad proxies.txt

:: 2) environment variable
set RESEARCHER_PROXIES=http://user:pass@1.2.3.4:8080,socks5://5.6.7.8:1080

:: 3) the Engines tab → Proxy pool → Add
```

Supported formats: `host:port`, `host:port:user:pass`, `http://user:pass@host:port`,
`socks5://user:pass@host:port` (SOCKS needs `PySocks`, already in
`requirements.txt`).

### Free proxy lists

The panel downloads free public proxy lists in parallel and tests them
**400+ at a time** (96 parallel checks), keeping the fastest working ones in
the pool. 16 sources are used (proxyscrape, proxifly, monosans, openproxylist,
proxyspace, proxy-list.download, TheSpeedX, roosterkid, mmpx12, rdavydov,
hookzof, zloi, ShiftyTR), merged round-robin so HTTP and SOCKS lists are both
represented.

- **Never duplicates:** the pool is keyed by normalized proxy URL; adding the
  same proxy again just re-enables it.
- **Dead proxies remove themselves:** after `RESEARCHER_PROXY_MAX_FAILS`
  failed checks (default 2) the proxy is dropped from the pool and from
  `proxies.txt` automatically.
- **Automatic refresh:** a background keeper checks the pool every
  `RESEARCHER_PROXY_REFRESH_MIN` minutes (default 30) and starts a new
  download+test job when fewer than `RESEARCHER_PROXY_MIN_HEALTHY` proxies
  (default 5) are healthy. Disable with `RESEARCHER_AUTO_PROXY_FETCH=0`.
- **From the panel:** Engines → Proxy pool → choose candidate count →
  “Fetch free proxies”.
- **From the CLI:** `python cli.py proxies --fetch --limit 400`.

Free proxies are untrusted and slow; expect roughly 5–15% to be alive, and they
die quickly. Use them for search discovery only, and prefer your own proxies for
anything sensitive. `proxies.json` stores health stats and is git-ignored
together with `proxies.txt` (both may contain credentials).

## How classification works

Rules are scoped so navigation/footer noise cannot win:

- `url` — path patterns such as `/forum/`, `/product/`, `/wiki/`
- `strong` — domain, title, meta description, keywords, generator
- `body` — visible text, low weight only

A category needs at least one strong (non-body) signal to win. On top of the
rules, known hosts (`github.com`, `hackthebox.com`, `pastebin.com`…) and
generator/tech fingerprints add hard boosts.

**Auto categories:** if a category name produced by the classifier does not
exist yet, it is inserted automatically and marked `auto`. You can remove
those from the Categories tab. Base categories are protected.

**Rank:** base 20, plus HTTPS, tagline quality, cybersecurity keyword hits,
classifier confidence and category interest; blogs/personal sites lose points.
Category weights are editable in `researcher/db.py` (`BASE_CATEGORIES`) and
`researcher/classify.py` (`CATEGORY_INTEREST`).

## Configuration

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `RESEARCHER_DB` | `data/researcher.db` | SQLite database path |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | panel bind address |
| `RESPECT_ROBOTS` | `1` | set `0` to ignore robots.txt (not recommended) |
| `SEARX_INSTANCES` | public list | comma separated SearXNG instances |
| `RESEARCHER_PROXIES` | empty | comma/newline separated proxies |
| `RESEARCHER_PROXY_FILE` | `proxies.txt` | proxy list file |
| `RESEARCHER_PROXY_ATTEMPTS` | `3` | proxies tried per blocked engine |
| `RESEARCHER_PROXY_ONLY` | `0` | set `1` to never search directly |
| `RESEARCHER_AUTO_PROXY_FETCH` | `1` | fetch free proxies on startup when the pool has none healthy |
| `RESEARCHER_AUTO_PROXY_LIMIT` | `600` | candidates tested by the automatic fetch |
| `RESEARCHER_PROXY_MIN_HEALTHY` | `5` | refresh the pool when fewer healthy proxies than this |
| `RESEARCHER_PROXY_REFRESH_MIN` | `30` | minutes between automatic pool checks |
| `RESEARCHER_PROXY_MAX_FAILS` | `2` | failed checks before a dead proxy is removed |
| `RESEARCHER_ENGINE_FALLBACK` | `1` | set `0` to disable falling back to a compatible engine |
| `RESEARCHER_FETCH_PROXY_FALLBACK` | `1` | retry blocked pages through a proxy |
| `RESEARCHER_FETCH_PROXY_ALWAYS` | `0` | crawl every page through a proxy |
| `CRT_TIMEOUT` | `25` | crt.sh timeout in seconds |

## Search engine notes

- `ddgs` drives DuckDuckGo, Bing, Google, Yahoo, Yandex, Mojeek; direct HTML
  scrapers back up Bing, Baidu, Yandex, Mojeek, Seznam, Brave, Ecosia, Yep,
  Marginalia and SearXNG.
- Engines that rarely block: **Wiby**, **Search My Site**, **MWMBL** (small-web
  indexes) and **URLScan**. URLScan is not a normal search engine: it queries
  public scan data by domain/TLD, e.g. `.ir` or `example.com`, and can return
  hundreds of domains per query. It is the best source for finding every
  domain under a TLD:
  `python cli.py discover ".ir" --engines urlscan --pages 3`.
- Statuses: `ok` (results), `empty` (no results), `blocked` (captcha/403/429/
  browser check), `error` (network or parse failure). Blocked engines are the
  ones a proxy can fix.
- When an engine is still blocked after the proxy attempts, it transparently
  falls back to a compatible engine so the search keeps producing results:
  Ecosia/Brave/Yep/Baidu → Bing, Mojeek → Marginalia → DuckDuckGo,
  SearXNG → DuckDuckGo, Google/Yandex → DuckDuckGo. The job log marks these
  as `(fallback: bing)`; the site is still stored under the engine you asked
  for. Disable with `RESEARCHER_ENGINE_FALLBACK=0`.
- `crt.sh` is slower and noisier but finds sites that search engines hide.
- Discovery is rate-limited (4 parallel searches, 8 parallel fetches) to stay
  polite; proxies add more retries, not more concurrency.

## Ethics / scope

This tool only reads public web pages. It does not log in, bypass paywalls,
exploit anything or scan ports. Keep `RESPECT_ROBOTS=1` and do not hammer
small sites. You are responsible for following the law and each site's terms.

## Project structure

```
app.py                  Flask panel + JSON API
cli.py                  headless commands
run.bat                 one-click start on Windows
researcher/
  db.py                 SQLite schema, queries, stats
  discover.py           search engines + crt.sh + proxy failover
  fetch.py              HTTP client, robots, retries, TLS fallback
  proxies.py            proxy pool, rotation, health, public list fetch
  extract.py            tagline/title/language/signals extraction
  classify.py           category rules, tags, ranking
  pipeline.py           jobs: discover → fetch → classify → store
  util.py               domain/url helpers, junk filtering
templates/index.html    panel markup
static/style.css        dark UI
static/app.js           panel logic (no build step)
data/                   SQLite database (created automatically)
```
