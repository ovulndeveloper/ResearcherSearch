<div align="center">

# 🔎 Researcher

<samp>FIND WEBSITES · CLASSIFY THEM · RANK THEM</samp>

A local **website research bot** for cybersecurity work: it searches **21 engines**,
fetches every page, extracts taglines, auto-detects categories, ranks each site
0–100 and stores everything in SQLite — with a dark web panel and a full CLI.

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)](https://sqlite.org/)
[![Engines](https://img.shields.io/badge/Search%20engines-21-f59e0b)]()
[![Deep search](https://img.shields.io/badge/Deep%20search-60%20pages-f97316)]()
[![Proxy pool](https://img.shields.io/badge/Proxy%20pool-auto%20refresh-8b5cf6)]()
[![Bookmarks](https://img.shields.io/badge/Bookmarks-seen%20tracking-3b82f6)]()
[![License](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-64748b)]()

[Quick start](#-quick-start) · [Screenshots](#-screenshots) · [How it works](#-how-it-works) · [CLI](#-cli) · [Configuration](#-configuration)

</div>

---

## ✨ Highlights

| | Feature |
|---|---|
| 🌍 | **21 search engines** — worldwide, multilingual, plus certificate transparency (`crt.sh`) |
| 🕳 | **Deep search** — paginate up to **60 result pages per engine**, deduplicated |
| 🎯 | **Domain / TLD filter** — `.ir`, `.com`, `.cz, .sk`, `example.org` … |
| 🛰 | **URLScan source** — find every domain under a TLD from public scan data |
| 🧠 | **Auto-classification** — forums, directories, shops, CTF, paste, docs, vendors, governments… |
| 📊 | **0–100 rank** tuned for security research (forums/directories/CTF up, blogs down) |
| 🏷 | **Rich extraction** — title, tagline, description, language, country, IP, server, generator |
| 🧦 | **Proxy pool** — free lists auto-downloaded, 400+ tested at once, dead ones removed automatically |
| 🔖 | **Bookmarks + Seen tracking** — blue = viewed, red = not viewed, filter by either |
| 🗄 | **Local SQLite** — one portable file, WAL mode, no database server |
| 💻 | **Panel + CLI** — everything works headless too |

---

## 📸 Screenshots

<p align="center">
  <img src="docs/screenshots/dashboard.jpg" alt="Dashboard" width="49%">
  <img src="docs/screenshots/sites.jpg" alt="Sites" width="49%">
</p>
<p align="center"><sub><b>Dashboard</b> · live totals, category chart, recent jobs &nbsp;|&nbsp; <b>Sites</b> · blue = seen, red = unseen, filters, bookmark stars</sub></p>

<p align="center">
  <img src="docs/screenshots/discover.jpg" alt="Discover" width="49%">
  <img src="docs/screenshots/dorksites.jpg" alt="Dork sites" width="49%">
</p>
<p align="center"><sub><b>Discover</b> · deep search, domain/TLD filter, 21 engines, dork box &nbsp;|&nbsp; <b>Dork sites</b> · manage the URLs found by dorks</sub></p>

<p align="center">
  <img src="docs/screenshots/engines.jpg" alt="Engines and proxy pool" width="49%">
  <img src="docs/screenshots/settings.jpg" alt="Settings" width="49%">
</p>
<p align="center"><sub><b>Engines</b> · per-engine totals and the proxy pool &nbsp;|&nbsp; <b>Settings</b> · AI on/off, workers, defaults, backups</sub></p>

<p align="center">
  <img src="docs/screenshots/bookmarks.jpg" alt="Bookmarks" width="49%">
  <img src="docs/screenshots/detail.jpg" alt="Site detail drawer" width="49%">
</p>
<p align="center"><sub><b>Bookmarks</b> · save sites to revisit &nbsp;|&nbsp; <b>Site detail</b> · tagline, signals, editable category and rank</sub></p>

---

## 🚀 Quick start

### Requirements

- **Python 3.10+**
- Windows, Linux or macOS
- No database server, no Redis, no Node.js

### Option 1 — one click (Windows)

1. Download the repository (`Code → Download ZIP`) or clone it.
2. Double-click **`run.bat`**.
3. Open **http://127.0.0.1:5000**.

`run.bat` installs the requirements and starts the panel.

### Option 2 — pip install

```bash
git clone https://github.com/ovulndeveloper/ResearcherSearch.git
cd ResearcherSearch
python -m pip install -r requirements.txt
python app.py
```

### Option 3 — Linux / macOS

```bash
git clone https://github.com/ovulndeveloper/ResearcherSearch.git
cd ResearcherSearch
chmod +x run.sh
./run.sh
```

Then open **http://127.0.0.1:5000**.

### Portable download (Windows + Linux)

Grab **`Researcher-portable.zip`** from the [Releases](https://github.com/ovulndeveloper/ResearcherSearch/releases) page, extract it anywhere and double-click:

- **Windows** → `run.bat`
- **Linux / macOS** → `run.sh` (first time: `chmod +x run.sh`)

The launcher creates its own `.venv`, installs the requirements once, starts the panel and opens the browser. Nothing is installed system-wide, and your database stays inside the extracted folder (`data/`).

**Windows standalone (no Python at all):** download **`Researcher.exe`** from the same Releases page and double-click it. It needs nothing installed, opens the panel in your browser and keeps its database in a `data` folder next to the exe.

### First real search

1. **Engines** tab → *Fetch free proxies* (400+ candidates are tested at once).
2. **Discover** tab → write a query, select engines, tick **Deep search**.
3. **Sites** tab → filter by category and rank, open a row, bookmark what matters.

---

## 🖥 Panel tour

| Tab | What you do there |
|---|---|
| **Dashboard** | Totals, average rank, category distribution, languages, sources, recent jobs |
| **Sites** | Search and filter by category / language / status / viewed / rank, sort, export CSV, open the detail drawer |
| **Bookmarks** | Save sites to revisit: add a URL or domain (optionally fetch + auto-classify), open or remove them |
| **Discover** | Run search queries with engine, region, deep-search, TLD filter and query expansion options; watch live progress; add domains manually; dork / parameter search |
| **Dork sites** | Manage URLs found by dorks: add by hand, save from the dork box, search, delete, clear all |
| **Engines** | Check every engine at once, see per-engine found/saved totals, manage the proxy pool |
| **Categories** | See all categories with counts, add your own, remove auto-added ones |
| **Settings** | AI on/off, parallel workers, proxy & robots behavior, Discover defaults; database backup; clear data |

### The Seen column

| Box | Meaning |
|---|---|
| 🟦 **blue** | Viewed — you opened this site |
| 🟥 **red** | Not viewed yet |

Opening a site marks it viewed automatically, and the Sites filter can show only viewed or only unviewed links. The **☆** button bookmarks a site; bookmarks have their own tab.

### Detail drawer

Click any row in Sites:

- tagline, description and link
- detection badges (category, language, country, HTTP status, technologies, cyber terms)
- editable **category**, **rank**, **tags** and **notes**
- raw detection signals as JSON
- source, query, first seen, last checked
- **Re-scan**, **Bookmark**, **Delete**

---

## 🔎 Dork / parameter search

The **Discover → Dork / parameter search** box searches by pattern, no domain needed. It runs the query on several engines **in parallel** and returns the full result URLs (query strings kept) — nothing is saved to the database.

Presets included: `inurl:php?id=`, `inurl:admin.php`, `intitle:"index of"`, `inurl:.git/config`, `inurl:wp-config.php`, `inurl:/.env`, `intitle:"phpinfo()"`, `filetype:sql`.

The box has its own engines, results per engine, **deep pages** (paginate each engine, 1–50) and a **region** (worldwide or a single country). Blocked engines are retried through the proxy pool, engines run in parallel, and every URL is de-duplicated.

Press **Save to Dork sites** to keep the results: they land in the **Dork sites** tab, where you can search, open, copy, delete them one by one or clear the whole list. Nothing is saved automatically.

This is for authorized security research: finding exposed endpoints and misconfigurations on systems you are allowed to test. It is not a tool for collecting personal information about people — do not use it to dox anyone.

---

## ⚙️ How it works

```mermaid
flowchart LR
  Q[Queries] --> E[21 engines]
  E --> U[Result URLs]
  U --> J[Dedupe + junk filter]
  U --> T[Domain / TLD filter]
  J --> F[Fetch pages]
  T --> F
  F --> X[Extract]
  X --> C[Classify]
  C --> R[Rank]
  R --> DB[(SQLite WAL)]
  DB --> P[Web panel]
  DB --> L[CLI]
```

Every search is a **job** stored in the database, so the panel can show progress, logs and history while the work runs in background threads.

### 1. Discovery

- Queries are split from the textarea (or expanded with category words: `forum`, `directory`, `shop`, `community`, `list`).
- Each engine is asked for the query. Four searches run in parallel to stay polite.
- **Deep search** keeps asking for the next page (`pages` 1–60) and removes duplicates. `ddgs`-driven engines and URLScan paginate internally with one bigger request; the other engines are paged one by one.
- A **domain filter** (`.ir`, `.com`, `example.org`…) is applied before anything is stored.
- Results are deduplicated by host and junk hosts/assets/trackers are dropped.

### 2. Fetching

Each candidate page is downloaded with a real browser user agent:

- redirects followed
- retries with backoff
- broken TLS handled with a verify-off fallback
- `robots.txt` respected by default (`RESPECT_ROBOTS=0` to disable)
- blocked or timed-out pages are retried through the proxy pool
- 8 pages fetched in parallel

### 3. Extraction

From each page: title, tagline (`og:description` → meta description → hero paragraph), description, generator/CMS, language (auto-detected), country from the TLD, resolved IP, HTTP status, server, and detection signals (forms, cart, threads, links, words, technologies, cybersecurity terms…).

### 4. Classification

Rules are scoped so navigation and footer noise cannot hijack a category:

| Scope | Matched against | Weight |
|---|---|---|
| `url` | URL path only | strong, but weaker deeper in the path |
| `strong` | domain, title, tagline, description, generator, keywords | full |
| `body` | visible text | low |

A category needs **at least one strong (non-body) signal** to win. On top of the rules:

- known hosts (`hackthebox.com`, `pastebin.com`, `github.com`…)
- CMS/tech fingerprints (Discourse, XenForo, Shopify, WooCommerce, MediaWiki…)
- TLD hints (`.gov` → government, `.edu` → education)
- host hints (`store.example.com` → shop, `forum.example.com` → forum)
- multilingual keywords (Czech, German, Spanish, French, Russian, Chinese, Korean…)
- cart / thread / login / link-density signals

If the winning category does not exist yet it is created automatically and marked **auto** (removable in the Categories tab).

### 5. Ranking

`rank` is a 0–100 research score:

```
20  base
+5  HTTPS
+8  good tagline (>= 40 chars)          +4 medium tagline (>= 15)
+3  title
+2 per cybersecurity term (max +16)
+8  classifier confidence
±   category interest (-12 … +16)
+3  long page (> 400 words)            -6 short page (< 40 words)
+3  has cart or forum thread
+2  English / unknown language
-6  blog or personal site
-12 no title and no tagline
────────────────────────────────────────
clamped to 0 … 100
```

Category interest is highest for **CTF (16)**, **forum / directory (14)**, **paste (12)**, **shop / marketplace (11)** and negative for blogs and personal pages.

### 6. Storage

- **SQLite** in WAL mode, one portable database (`data/researcher.db`)
- per-operation connections → safe with parallel workers
- full-ish text search over domain, title, tagline, tags and notes
- CSV export of any filtered view

---

## 🛰 Search engines

| Engine | Type | Notes |
|---|---|---|
| DuckDuckGo | general | `ddgs` + HTML fallback |
| Bing | general | `ddgs` + HTML fallback |
| Google | general | `ddgs` + HTML fallback |
| Yahoo | general | `ddgs` |
| Yandex | general | `ddgs` + HTML fallback |
| Baidu | general (CN) | mobile + desktop endpoints, proxy friendly |
| Mojeek | independent | own index, strict bot walls |
| Seznam | general (CZ) | very reliable, Czech results |
| Brave | independent | strict rate limits |
| Ecosia | meta | Bing-powered, Cloudflare |
| Yep | independent | JSON API, bot walls |
| Marginalia | small web | great for obscure sites |
| SearXNG | meta | public instances, browser checks |
| Wiby | small web | rarely blocks |
| Search My Site | small web | rarely blocks |
| MWMBL | small web | community index |
| URLScan | domain data | search public scans by domain/TLD |
| crt.sh | certificates | keyword search in certificate names |
| Common Crawl | web index | the raw crawl of the whole web — finds sites search engines delist |
| Wayback Machine | archive | archived pages, including sites that are dead or blocked today |
| Ahmia | onion | Tor hidden services that never appear in normal search |

**Engines that rarely block:** Wiby, Search My Site, MWMBL and URLScan.

**URLScan is special:** it is not a normal keyword engine. It searches public scan data by domain, so `.ir` or `example.com` as the query returns hosts under that domain. It is the best way to enumerate a TLD:

```bash
python cli.py discover ".ir" --engines urlscan --pages 3 --domain .ir
```

**Fallback:** when an engine is still blocked after the proxy attempts, the same query is sent to a compatible engine (Ecosia/Brave/Yep/Baidu → Bing, Mojeek → Marginalia → DuckDuckGo, SearXNG → DuckDuckGo, Google/Yandex → DuckDuckGo). The job log marks it as `(fallback: bing)`. Disable with `RESEARCHER_ENGINE_FALLBACK=0`.

---

## 🧦 Proxies

Public engines protect themselves: captchas, `403`, `429`, “verify you are human”, browser checks. The panel reports those as **blocked** instead of pretending the engine returned zero results, then retries through the proxy pool.

### Add proxies

```bat
:: 1) proxies.txt in the project folder (one per line)
notepad proxies.txt

:: 2) environment variable
set RESEARCHER_PROXIES=http://user:pass@1.2.3.4:8080,socks5://5.6.7.8:1080

:: 3) the Engines tab -> Proxy pool -> Add
```

Supported formats:

```
host:port
host:port:user:pass
user:pass@host:port
http://user:pass@host:port
socks5://user:pass@host:port
```

SOCKS needs `PySocks` (already in `requirements.txt`).

### Free proxy lists

The panel downloads **16 public lists in parallel** and tests them **400+ at a time** with 96 parallel checks, keeping the fastest working proxies.

- **Never duplicates** — the pool is keyed by normalized proxy URL.
- **Dead proxies remove themselves** after `RESEARCHER_PROXY_MAX_FAILS` failed checks (default 2).
- **Automatic refresh** every `RESEARCHER_PROXY_REFRESH_MIN` minutes (default 30) when fewer than `RESEARCHER_PROXY_MIN_HEALTHY` proxies (default 5) are healthy.
- Sources: proxyscrape, proxifly, monosans, openproxylist, proxyspace, proxy-list.download, TheSpeedX, roosterkid, mmpx12, rdavydov, hookzof, zloi, ShiftyTR.
- HTTP and SOCKS5 lists are merged round-robin.

Free proxies are untrusted and slow — expect ~5–15% to be alive, and they die fast. Use them for search discovery only; prefer your own proxies for anything sensitive. `proxies.txt` and `proxies.json` may contain credentials and are git-ignored.

---

## 🤖 AI agents (MCP)

The bot ships a small MCP server (`mcp_server.py`, stdlib only) so AI agents can use its search directly. Tools exposed:

| Tool | What the AI can do |
|---|---|
| `search_web` | Search with any of the 21 sources (`query`, `engine`, `limit`, `pages`) |
| `discover_sites` | Search several engines for a topic and save new domains into the database |
| `dork_search` | Run `inurl:` / `intitle:` / `filetype:` dorks and get full URLs back |
| `save_dork_sites` | Store dork URLs in the Dork sites collection |
| `list_dork_sites` | Read the saved dork sites |
| `list_sites` | Query the stored sites (text, category, status, min rank) |
| `site_stats` | Totals, categories, languages and sources |

### OpenCode

Add to `opencode.json` (project) or `~/.config/opencode/opencode.json` (global):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "researcher": {
        "type": "local",
        "command": ["python", "C:\\path\\to\\ResearcherSearch\\mcp_server.py"],
        "protocol": "legacy"
      }
    }
  }
}
```

Or with the CLI: `opencode mcp add researcher -- python C:\path\to\ResearcherSearch\mcp_server.py`

Then just ask: *"Use researcher to search for Iranian cyber forums"*.

### Codex

Add to `~/.codex/config.toml`:

```toml
[mcp_servers.researcher]
command = "python"
args = ["C:\\path\\to\\ResearcherSearch\\mcp_server.py"]
```

Use `RESEARCHER_DB` in the server environment if you want the AI to read a different database than the panel.

---

## 💻 CLI

```bat
:: discover and fetch
python cli.py discover "cyber security forum,hacking shop,osint directory" --engines ddg bing --limit 15 --max 200

:: deep search: 50 pages per engine, only .ir domains
python cli.py discover "cyber security forum site:.ir" --engines bing seznam --limit 10 --pages 50 --domain .ir --max 1500

:: collect domains only, do not fetch pages
python cli.py discover "bug bounty platform" --engines bing --no-fetch

:: add your own list (text or a file)
python cli.py add my-domains.txt

:: query the database
python cli.py list --category forum --min-rank 50
python cli.py list --language de --q security

:: retry failed sites
python cli.py rescan --status failed --limit 30

:: detect categories again for unclassified sites
python cli.py reclassify

:: statistics
python cli.py stats

:: engine check: every engine once, saved to the database
python cli.py check-engines "cyber security forum" --limit 5
python cli.py engines

:: proxy pool
python cli.py proxies --add http://user:pass@1.2.3.4:8080
python cli.py proxies --check
python cli.py proxies --fetch --limit 400
python cli.py proxies
```

Use `--db path\to\file.db` to select another database.

---

## 🔧 Configuration

| Environment variable | Default | Meaning |
|---|---|---|
| `RESEARCHER_DB` | `data/researcher.db` | SQLite database path |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | panel bind address |
| `RESPECT_ROBOTS` | `1` | set `0` to ignore robots.txt (not recommended) |
| `SEARX_INSTANCES` | public list | comma separated SearXNG instances |
| `RESEARCHER_PROXIES` | empty | comma/newline separated proxies |
| `RESEARCHER_PROXY_FILE` | `proxies.txt` | proxy list file |
| `RESEARCHER_PROXY_ATTEMPTS` | `3` | proxies tried per blocked engine |
| `RESEARCHER_PROXY_ONLY` | `0` | set `1` to never search directly |
| `RESEARCHER_AUTO_PROXY_FETCH` | `1` | auto download free proxies when unhealthy |
| `RESEARCHER_AUTO_PROXY_LIMIT` | `600` | candidates tested by the automatic fetch |
| `RESEARCHER_PROXY_MIN_HEALTHY` | `5` | refresh when fewer healthy proxies |
| `RESEARCHER_PROXY_REFRESH_MIN` | `30` | minutes between automatic pool checks |
| `RESEARCHER_PROXY_MAX_FAILS` | `2` | failed checks before a proxy is removed |
| `RESEARCHER_ENGINE_FALLBACK` | `1` | fall back to a compatible engine |
| `RESEARCHER_SEARCH_WORKERS` | `8` | engines searched in parallel |
| `RESEARCHER_FETCH_WORKERS` | `12` | pages fetched in parallel |

Most of these can also be changed from the **Settings** tab; saved values live in the SQLite database and are applied immediately. An environment variable that is set explicitly still wins over a saved setting.
| `RESEARCHER_FETCH_PROXY_FALLBACK` | `1` | retry blocked pages through a proxy |
| `RESEARCHER_FETCH_PROXY_ALWAYS` | `0` | crawl every page through a proxy |
| `CRT_TIMEOUT` | `25` | crt.sh timeout (seconds) |

---

## 🗂 Project structure

```
ResearcherSearch/
├─ app.py                  Flask panel + JSON API
├─ cli.py                  headless commands
├─ mcp_server.py           MCP server for AI agents (OpenCode, Codex...)
├─ run.bat                 one-click start (Windows)
├─ run.sh                  one-click start (Linux / macOS)
├─ requirements.txt
├─ researcher/
│  ├─ db.py                SQLite schema, queries, stats, migrations
│  ├─ discover.py          21 engines + crt.sh + proxy failover + fallbacks
│  ├─ fetch.py             HTTP client, robots.txt, retries, TLS fallback
│  ├─ proxies.py           proxy pool, rotation, health, public list fetch
│  ├─ extract.py           tagline/title/language/signals extraction
│  ├─ classify.py          category rules, tags, ranking
│  ├─ pipeline.py          jobs: discover -> fetch -> classify -> store
│  └─ util.py              domain/url helpers, junk filtering
├─ templates/
│  └─ index.html           panel markup
├─ static/
│  ├─ style.css            dark UI
│  └─ app.js               panel logic (no build step)
├─ docs/
│  └─ screenshots/         your screenshots go here
└─ data/                   SQLite database (created automatically)
```

---

## ❓ FAQ

**An engine shows 0 results / blocked. Why?**
Search engines rate-limit and run bot protection. Open the **Engines** tab to see the status (`ok`, `empty`, `blocked`, `error`). Add a proxy or wait; the bot also falls back to a compatible engine.

**Why are some sites unclassified?**
The page had no strong signal (or was blocked). Press **Re-classify** in Sites or add a category manually in the drawer.

**Where is my data?**
`data/researcher.db` (SQLite). Copy that one file to move everything.

**How do I reset?**
Delete `data/researcher.db` (or remove the `sites` rows). A backup is made before big changes.

**Why do free proxies die?**
They are public, overloaded and short-lived. The pool removes dead ones and refreshes itself. Your own proxy is far more reliable.

**Is it legal?**
It reads public pages and respects robots.txt by default. You are responsible for following the law and each site’s terms.

---

## 🛡 Ethics / scope

This tool only reads public web pages. It does not log in, bypass paywalls, exploit anything or scan ports. Keep `RESPECT_ROBOTS=1` and do not hammer small sites. Use it for authorized research only.

---

## 🤝 Contributing

Issues and pull requests are welcome. Keep the panel dependency-light (vanilla JS, no build step) and add a test or a manual verification note for new engines.

---

## 📄 License

[MIT](LICENSE) © ovulndeveloper

<div align="center">
<sub>Built for people who explore the web for a living.</sub>
</div>
