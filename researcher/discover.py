"""Website discovery through public search engines and certificate transparency.

The panel tries a search engine directly first; when the answer looks like a
bot wall (captcha / 403 / 429 / "verify you are human") it retries through the
proxy pool, rotating proxies until one answers. Every engine accepts a proxy so
`ddgs` and direct scrapers behave the same way.

New engines: Seznam (Czech), Brave, Ecosia, Yep, Marginalia. They are all
optional: a blocked engine is reported as ``blocked`` in the panel instead of
silently returning zero results.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

from .fetch import USER_AGENTS, session_for_proxy
from .proxies import get_pool
from .util import JUNK_HOSTS, is_junk, parse_host, split_domain

try:  # optional but strongly recommended
    from ddgs import DDGS
except Exception:  # pragma: no cover - dependency missing
    DDGS = None

SEARX_INSTANCES = [
    u.strip() for u in os.environ.get(
        "SEARX_INSTANCES",
        "https://searx.be,https://search.inetol.net,https://baresearch.org,"
        "https://search.hbubli.cc,https://opnxng.com,https://priv.au",
    ).split(",") if u.strip()
]

ENGINE_LABELS = {
    "ddg": "DuckDuckGo",
    "bing": "Bing",
    "google": "Google",
    "yahoo": "Yahoo",
    "yandex": "Yandex",
    "baidu": "Baidu",
    "mojeek": "Mojeek",
    "seznam": "Seznam (CZ)",
    "brave": "Brave",
    "ecosia": "Ecosia",
    "yep": "Yep",
    "marginalia": "Marginalia",
    "searx": "SearXNG",
    "wiby": "Wiby (small web)",
    "searchmysite": "Search My Site",
    "mwmbl": "MWMBL",
    "urlscan": "URLScan (domain/TLD)",
    "crt": "crt.sh (certificates)",
    "commoncrawl": "Common Crawl (all web)",
    "wayback": "Wayback Machine (archive)",
    "ahmia": "Ahmia (onion / dark web)",
}

DDGS_BACKEND = {
    "ddg": "auto",
    "bing": "bing",
    "google": "google",
    "yahoo": "yahoo",
    "yandex": "yandex",
    "mojeek": "mojeek",
}

# Marks pages that are bot walls instead of result pages.
BLOCK_HINTS = (
    "captcha", "verification", "verify you", "verify that you", "challenge",
    "unusual traffic", "access denied", "security check", "not a bot",
    "are you a robot", "too many requests", "rate limit", "blocked",
    "enable javascript", "enable js", "proof of work", "checking your browser",
    "just a moment", "attention required",
)

_UA = USER_AGENTS[0]


# --------------------------------------------------------------------- helpers
def _blocked(engine: str, detail: str = "") -> str:
    return f"blocked: {engine}: {detail or 'bot wall or rate limit'}"


def is_block_error(error: str) -> bool:
    low = (error or "").lower()
    return low.startswith("blocked") or low.startswith("captcha") or any(
        hint in low for hint in ("captcha", "403", "429", "verification", "challenge",
                                 "rate limit", "access denied", "security check")
    )


def _looks_blocked(html: str, status: int = 200) -> bool:
    if status in (401, 403, 429, 503):
        return True
    head = (html or "")[:200_000].lower()
    return any(hint in head for hint in BLOCK_HINTS)


def _headers(lang: str = "en-US,en;q=0.9") -> dict:
    return {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": lang,
        "Accept-Encoding": "gzip, deflate",
        "Upgrade-Insecure-Requests": "1",
    }


def _get(session: requests.Session, url: str, **kwargs) -> requests.Response | None:
    try:
        kwargs.setdefault("timeout", 20)
        kwargs.setdefault("headers", _headers())
        return session.get(url, **kwargs)
    except requests.RequestException:
        return None


def _unwrap_bing(href: str) -> str:
    """Bing wraps result links as /ck/a?...&u=a1<base64url>."""
    if "bing.com/ck/a" in href or "/ck/a?" in href:
        qs = parse_qs(urlparse(href).query)
        token = (qs.get("u") or [""])[0]
        if token.startswith("a1"):
            token = token[2:]
            token += "=" * (-len(token) % 4)
            try:
                return base64.urlsafe_b64decode(token).decode("utf-8", "replace")
            except Exception:
                return href
    return href


def _unwrap_ddg(href: str) -> str:
    if "duckduckgo.com/l/" in href:
        qs = parse_qs(urlparse(href).query)
        if qs.get("uddg"):
            return qs["uddg"][0]
    return href


def _absolute(urls: list[str]) -> list[str]:
    out = []
    for url in urls:
        if not url:
            continue
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http"):
            out.append(url)
    return out


def _collect_links(soup: BeautifulSoup, selectors: list[str],
                   exclude: tuple[str, ...] = ()) -> list[str]:
    urls: list[str] = []
    for selector in selectors:
        for a in soup.select(selector):
            href = (a.get("href") or "").strip()
            if href.startswith("//"):
                href = "https:" + href
            if not href.startswith("http"):
                continue
            if exclude and any(token in href for token in exclude):
                continue
            urls.append(href)
        if urls:
            break
    return urls


def _dedupe(urls: list[str]) -> list[str]:
    seen, out = set(), []
    for url in urls:
        host = parse_host(url)
        if not host or host in seen or is_junk(url):
            continue
        seen.add(host)
        out.append(url)
    return out


def _ddgs(backend: str, query: str, limit: int, region: str = "",
          proxy: str = "") -> tuple[list[str], str]:
    if DDGS is None:
        return [], "ddgs package not installed (pip install ddgs)"
    kwargs = {"max_results": limit, "backend": backend}
    if region and region not in ("wt-wt", "", "worldwide"):
        kwargs["region"] = region
    last = ""
    for attempt in range(2):
        try:
            with DDGS(timeout=20, proxy=proxy or None) as client:
                rows = client.text(query, **kwargs)
            urls = _absolute([str(r.get("href") or r.get("url") or "") for r in rows or []])
            if urls:
                return urls[:limit], ""
            last = "no results"
        except Exception as exc:
            last = f"{type(exc).__name__}: {str(exc)[:100]}"
            if attempt == 0:
                time.sleep(1.2)
    return [], f"ddg-{backend}: {last}"


# --------------------------------------------------------------------- engines
def search_ddg(session: requests.Session, query: str, limit: int, region: str = "",
               proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    urls, err = _ddgs(DDGS_BACKEND["ddg"], query, limit, region, proxy)
    if urls:
        return urls, ""
    try:
        resp = session.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query, "kl": region or "wt-wt", "s": page * 25},
            timeout=18,
            headers={**_headers(), "Referer": "https://html.duckduckgo.com/"},
        )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            links = [_unwrap_ddg(u) for u in _collect_links(soup, [".result__a"])]
            if links:
                return links[:limit], ""
            if _looks_blocked(resp.text, resp.status_code):
                return [], _blocked("ddg")
        elif resp.status_code in (202, 403, 429):
            return [], _blocked("ddg", f"HTTP {resp.status_code}")
    except requests.RequestException:
        pass
    return [], err or "ddg: no results"


def search_bing(session: requests.Session, query: str, limit: int, region: str = "",
                proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    urls, err = _ddgs(DDGS_BACKEND["bing"], query, limit, region, proxy)
    if urls:
        return urls, ""
    try:
        params = {"q": query, "count": max(min(limit, 50), 20), "first": page * 10 + 1,
                  "setlang": "en"}
        if region and region not in ("wt-wt", "", "worldwide"):
            params["cc"] = region.split("-")[-1].upper()
        resp = _get(session, "https://www.bing.com/search", params=params)
        if resp is not None:
            soup = BeautifulSoup(resp.text, "html.parser")
            links = [_unwrap_bing(u) for u in _collect_links(
                soup, ["li.b_algo h2 a", "#b_results h2 a"], exclude=("bing.com", "microsoft.com"))]
            links = [u for u in links if "bing.com/ck/a" not in u]
            if links:
                return links[:limit], ""
            if _looks_blocked(resp.text, resp.status_code):
                return [], _blocked("bing", f"HTTP {resp.status_code}")
    except Exception:
        pass
    return [], err or "bing: no results"


def search_google(session: requests.Session, query: str, limit: int, region: str = "",
                  proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    urls, err = _ddgs(DDGS_BACKEND["google"], query, limit, region, proxy)
    if urls:
        return urls, ""
    try:
        params = {"q": query, "num": max(min(limit, 100), 20), "hl": "en", "gbv": "1",
                  "start": page * 10}
        if region and region not in ("wt-wt", "", "worldwide"):
            params["gl"] = region.split("-")[-1].lower()
        resp = _get(session, "https://www.google.com/search", params=params)
        if resp is not None and resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            links = _collect_links(soup, ["div.yuRUbf a", "a h3", "div#search a"],
                                   exclude=("google.", "gstatic.", "accounts.google"))
            links = [u for u in links if u.startswith("http")]
            if links:
                return links[:limit], ""
            if _looks_blocked(resp.text, resp.status_code):
                return [], _blocked("google", "javascript/consent wall")
    except Exception:
        pass
    return [], err or "google: no results"


def search_yahoo(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    return _ddgs(DDGS_BACKEND["yahoo"], query, limit, region, proxy)


def search_yandex(session: requests.Session, query: str, limit: int, region: str = "",
                  proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    urls, err = _ddgs(DDGS_BACKEND["yandex"], query, limit, region, proxy)
    if urls:
        return urls, ""
    try:
        resp = session.get(
            "https://yandex.com/search/",
            params={"text": query, "p": page},
            timeout=18,
            headers=_headers("en-US,en;q=0.9,ru;q=0.8"),
        )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            links = _collect_links(soup, ["a.Link_theme_normal", "li.serp-item h2 a",
                                          "a.OrganicTitle-Link", "a[href^='http']"],
                                   exclude=("yandex.", "ya.ru"))
            if links:
                return links[:limit], ""
            if _looks_blocked(resp.text, resp.status_code):
                return [], _blocked("yandex", "verification page")
        elif resp.status_code in (403, 429):
            return [], _blocked("yandex", f"HTTP {resp.status_code}")
    except requests.RequestException:
        pass
    return [], err or "yandex: no results (captcha or rate limit)"


def search_baidu(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Baidu: prime the cookie jar, then try the mobile and desktop endpoints."""
    headers = _headers("zh-CN,zh;q=0.9,en;q=0.8")
    headers.update({"Referer": "https://www.baidu.com/",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
    try:
        session.get("https://www.baidu.com/", timeout=10, headers=headers)
    except requests.RequestException:
        pass

    last = "baidu: no results"
    blocked_seen = ""
    endpoints = [
        ("https://www.baidu.com/s", "wd"),
        ("https://m.baidu.com/s", "word"),
        ("https://www.baidu.com/from=844b/s", "wd"),
    ]
    for endpoint, key in endpoints:
        try:
            resp = session.get(endpoint, params={key: query, "rn": max(limit, 10), "pn": page * 10},
                               timeout=20, headers=headers)
        except requests.RequestException as exc:
            last = f"baidu: {str(exc)[:90]}"
            continue
        if resp.status_code != 200:
            last = f"baidu: HTTP {resp.status_code}"
            if resp.status_code in (403, 429):
                return [], _blocked("baidu", f"HTTP {resp.status_code}")
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        if _looks_blocked(resp.text, resp.status_code) and not soup.select("h3 a"):
            blocked_seen = _blocked("baidu", "security verification page")
            last = blocked_seen
            continue

        anchors = soup.select("div.result h3 a, div.c-container h3 a, h3.t a, h3 a")
        urls: list[str] = []
        redirects: list[str] = []
        for a in anchors:
            real = (a.get("mu") or "").strip()
            href = (a.get("href") or "").strip()
            if real.startswith("http"):
                urls.append(real)
            elif href.startswith("http") and "baidu.com/link" not in href:
                urls.append(href)
            elif href:
                redirects.append(href if href.startswith("http") else "https://www.baidu.com" + href)
            if len(urls) >= limit:
                break

        for link in redirects[: max(0, limit - len(urls))]:
            try:
                hop = session.get(link, timeout=8, allow_redirects=True, stream=True, headers=headers)
                final = hop.url
                hop.close()
                if final.startswith("http") and "baidu.com" not in final:
                    urls.append(final)
            except requests.RequestException:
                continue
            if len(urls) >= limit:
                break

        urls = _dedupe(urls)[:limit]
        if urls:
            return urls, ""
        last = "baidu: no results (blocked or empty)"
    return [], blocked_seen or last


def search_mojeek(session: requests.Session, query: str, limit: int, region: str = "",
                  proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    urls, err = _ddgs(DDGS_BACKEND["mojeek"], query, limit, region, proxy)
    if urls:
        return urls, ""
    try:
        resp = _get(session, "https://www.mojeek.com/search", params={"q": query, "s": page * 10})
    except Exception:
        resp = None
    if resp is None:
        return [], err or "mojeek: connection failed"
    if resp.status_code != 200:
        return [], _blocked("mojeek", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"mojeek: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["ul.results-standard h2 a", "a.title"], exclude=("mojeek.com",))
    if links:
        return _dedupe(links)[:limit], ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("mojeek", "captcha page")
    return [], err or "mojeek: no results"


def search_seznam(session: requests.Session, query: str, limit: int, region: str = "",
                  proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Seznam (Czech) returns plain HTML results and is not as aggressive as Google."""
    try:
        resp = _get(session, "https://search.seznam.cz/", params={"q": query, "from": page * 10},
                    headers=_headers("cs-CZ,cs;q=0.9,en;q=0.7"))
    except Exception as exc:
        return [], f"seznam: {str(exc)[:90]}"
    if resp is None:
        return [], "seznam: connection failed"
    if resp.status_code != 200:
        return [], _blocked("seznam", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"seznam: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["h3 a", "a[data-dot='title']"],
                           exclude=("seznam.cz", "mapy.com", "mapy.cz"))
    if links:
        return _dedupe(links)[:limit], ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("seznam", "bot wall")
    return [], "seznam: no results"


def search_brave(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    try:
        resp = _get(session, "https://search.brave.com/search",
                    params={"q": query, "offset": page * 10})
    except Exception as exc:
        return [], f"brave: {str(exc)[:90]}"
    if resp is None:
        return [], "brave: connection failed"
    if resp.status_code != 200:
        return [], _blocked("brave", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"brave: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(
        soup,
        ["a.heading-serpresult", "div.snippet a[href^='http']", "#results a[href^='http']"],
        exclude=("brave.com", "search.brave.com"),
    )
    if links:
        return _dedupe(links)[:limit], ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("brave", "bot wall")
    return [], "brave: no results"


def search_ecosia(session: requests.Session, query: str, limit: int, region: str = "",
                  proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    try:
        resp = _get(session, "https://www.ecosia.org/search", params={"q": query, "p": page})
    except Exception as exc:
        return [], f"ecosia: {str(exc)[:90]}"
    if resp is None:
        return [], "ecosia: connection failed"
    if resp.status_code != 200:
        return [], _blocked("ecosia", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"ecosia: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["a.result__link", "article a[href^='http']", "h2 a"],
                           exclude=("ecosia.org",))
    if links:
        return _dedupe(links)[:limit], ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("ecosia", "bot wall")
    return [], "ecosia: no results"


def search_yep(session: requests.Session, query: str, limit: int, region: str = "",
               proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    headers = {**_headers(), "Accept": "application/json", "Referer": "https://yep.com/",
               "Origin": "https://yep.com"}
    try:
        resp = session.get(
            "https://api.yep.com/fs/2/search",
            params={"client": "web", "gl": "all", "limit": max(limit, 20),
                    "offset": page * max(limit, 20),
                    "no_correct": "false", "q": query, "safeSearch": "off", "type": "web"},
            timeout=20, headers=headers,
        )
    except requests.RequestException as exc:
        return [], f"yep: {str(exc)[:90]}"
    if resp.status_code != 200:
        return [], _blocked("yep", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"yep: HTTP {resp.status_code}"
    try:
        data = resp.json()
    except ValueError:
        return [], "yep: invalid JSON"
    rows = data.get("results") if isinstance(data, dict) else data
    urls: list[str] = []
    for row in rows or []:
        if isinstance(row, dict):
            url = row.get("url") or row.get("link") or row.get("href") or ""
        elif isinstance(row, (list, tuple)) and row:
            url = str(row[0])
        else:
            url = str(row)
        if url.startswith("http"):
            urls.append(url)
    urls = _dedupe(urls)
    if urls:
        return urls[:limit], ""
    return [], "yep: no results"


def search_marginalia(session: requests.Session, query: str, limit: int, region: str = "",
                      proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Marginalia indexes the small/independent web (great for obscure sites)."""
    try:
        resp = _get(session, "https://search.marginalia.nu/search",
                    params={"query": query, "s": page * 10})
    except Exception as exc:
        return [], f"marginalia: {str(exc)[:90]}"
    if resp is None:
        return [], "marginalia: connection failed"
    if resp.status_code != 200:
        return [], _blocked("marginalia", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"marginalia: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(
        soup, ["div.card a[href^='http']", "h2 a[href^='http']", "a[href^='http']"],
        exclude=("marginalia.nu", "marginalia-search.com", "ip2location.com",
                 "creativecommons.org", "github.com/MarginResearch"),
    )
    urls = _dedupe(links)
    if urls:
        return urls[:limit], ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("marginalia", "bot wall")
    return [], "marginalia: no results"


def search_wiby(session: requests.Session, query: str, limit: int, region: str = "",
                proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Wiby: curated index of the small/old web, very scraper friendly."""
    try:
        resp = _get(session, "https://wiby.me/", params={"q": query, "p": page + 1})
    except Exception as exc:
        return [], f"wiby: {str(exc)[:90]}"
    if resp is None:
        return [], "wiby: connection failed"
    if resp.status_code != 200:
        return [], _blocked("wiby", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"wiby: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["a[href^='http']"], exclude=("wiby.me", "wiby.org"))
    urls = _dedupe(links)
    if urls:
        return urls[:limit], ""
    return [], "wiby: no results"


def search_searchmysite(session: requests.Session, query: str, limit: int, region: str = "",
                        proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Search My Site: independent and personal websites."""
    try:
        resp = _get(session, "https://searchmysite.net/search/", params={"q": query})
    except Exception as exc:
        return [], f"searchmysite: {str(exc)[:90]}"
    if resp is None:
        return [], "searchmysite: connection failed"
    if resp.status_code != 200:
        return [], _blocked("searchmysite", f"HTTP {resp.status_code}") \
            if resp.status_code in (403, 429) else f"searchmysite: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["div.search-result a[href^='http']", "a[href^='http']"],
                           exclude=("searchmysite.net",))
    urls = _dedupe(links)
    if urls:
        return urls[:limit], ""
    return [], "searchmysite: no results"


def search_mwmbl(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """MWMBL: community-run index of the small web."""
    try:
        resp = _get(session, "https://mwmbl.org/", params={"q": query})
    except Exception as exc:
        return [], f"mwmbl: {str(exc)[:90]}"
    if resp is None:
        return [], "mwmbl: connection failed"
    if resp.status_code != 200:
        return [], _blocked("mwmbl", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"mwmbl: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    links = _collect_links(soup, ["div.header-grid a[href^='http']", "main a[href^='http']",
                                  "a[href^='http']"],
                           exclude=("mwmbl.org", "github.com", "mozilla.org"))
    urls = _dedupe(links)
    if urls:
        return urls[:limit], ""
    return [], "mwmbl: no results"


URLSCAN_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "site", "http", "https",
    "www", "com", "net", "org", "search", "engine", "page",
}


def search_urlscan(session: requests.Session, query: str, limit: int, region: str = "",
                   proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """URLScan.io: public scan data, searched by domain/TLD or URL keyword."""
    text = (query or "").strip().lower()
    domain = ""
    match = re.search(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", text)
    if match:
        domain = match.group(0)
    else:
        match = re.search(r"\.([a-z]{2,})\b", text)
        if match:
            domain = match.group(1)
    words = [w for w in re.findall(r"[a-z0-9]{3,}", text)
             if w not in URLSCAN_STOPWORDS and w != domain]
    parts = []
    if domain:
        parts.append(f"page.domain:{domain}")
    if words:
        parts.append(f"page.url:{words[0]}")
    if not parts:
        return [], "urlscan: write a domain/TLD (.ir, example.com) or a keyword"
    q = " AND ".join(parts)
    limit = max(1, min(600, limit))

    urls: list[str] = []
    seen: set[str] = set()
    after = ""
    for _ in range(6):
        params = {"q": q, "size": 100}
        if after:
            params["search_after"] = after
        try:
            resp = session.get("https://urlscan.io/api/v1/search/", params=params,
                               headers=_headers(), timeout=20)
        except requests.RequestException as exc:
            return urls, ("" if urls else f"urlscan: {str(exc)[:90]}")
        if resp.status_code != 200:
            err = _blocked("urlscan", f"HTTP {resp.status_code}") \
                if resp.status_code in (403, 429) else f"urlscan: HTTP {resp.status_code}"
            return urls, ("" if urls else err)
        try:
            data = resp.json()
        except ValueError:
            return urls, ("" if urls else "urlscan: invalid JSON")
        rows = data.get("results") or []
        if not rows:
            break
        for row in rows:
            page_data = row.get("page") or {}
            dom = (page_data.get("domain") or "").strip()
            if dom and dom not in seen:
                seen.add(dom)
                urls.append(f"https://{dom}")
                if len(urls) >= limit:
                    return urls, ""
        after = ",".join(str(v) for v in (rows[-1].get("sort") or []))
        if not after or not data.get("has_more"):
            break
    if urls:
        return urls, ""
    return [], "urlscan: no results"


def search_searx(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    last_error = "searx: no instance reachable"
    blocked = 0
    for instance in SEARX_INSTANCES:
        base = instance.rstrip("/")
        # 1) JSON API (fast, only enabled on some instances)
        try:
            resp = session.get(
                f"{base}/search",
                params={"q": query, "format": "json", "language": "all", "pageno": page + 1},
                timeout=10,
                headers={**_headers(), "Accept": "application/json"},
            )
        except requests.RequestException:
            last_error = f"searx: failed on {base}"
            continue
        if resp.status_code == 200:
            try:
                data = resp.json()
            except ValueError:
                data = None
            if isinstance(data, dict):
                urls = _absolute([r.get("url", "") for r in data.get("results", [])])
                urls = _dedupe(urls)
                if urls:
                    return urls[:limit], ""
                last_error = f"searx: empty response on {base}"
                continue
            if _looks_blocked(resp.text, resp.status_code):
                blocked += 1
                last_error = _blocked("searx", f"browser check on {base}")
                if blocked >= 2:
                    break
                continue
        elif resp.status_code in (403, 429):
            blocked += 1
            last_error = _blocked("searx", f"HTTP {resp.status_code} on {base}")
            if blocked >= 2:
                break
            continue

        # 2) HTML fallback
        try:
            html_resp = session.get(
                f"{base}/search", params={"q": query, "pageno": page + 1}, timeout=10,
                headers=_headers(),
            )
            if html_resp.status_code == 200:
                soup = BeautifulSoup(html_resp.text, "html.parser")
                links = _collect_links(
                    soup, ["article.result h3 a", "div.result h3 a", ".result h3 a"],
                    exclude=(base.split("//")[-1],),
                )
                links = _dedupe(links)
                if links:
                    return links[:limit], ""
                if _looks_blocked(html_resp.text, html_resp.status_code):
                    blocked += 1
                    last_error = _blocked("searx", f"browser check on {base}")
                    if blocked >= 2:
                        break
                    continue
            last_error = f"searx: HTTP {html_resp.status_code} on {base}"
        except requests.RequestException:
            last_error = f"searx: failed on {base}"

    return [], last_error


def search_crt(session: requests.Session, query: str, limit: int, region: str = "",
               proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Find hosts whose certificates mention the keyword (wildcard identity search)."""
    keyword = query.replace("site:", "").strip().split()[0][:40]
    if len(keyword) < 3:
        return [], "crt: keyword too short"
    timeout = max(10, min(60, int(os.environ.get("CRT_TIMEOUT", "25") or 25)))
    proxies = {"http": proxy, "https": proxy} if proxy else None
    resp = None
    last_error = ""
    # crt.sh answers 502/503 regularly; one quick retry usually fixes it.
    for attempt in range(2):
        try:
            # A fresh one-shot request: the shared session retries connection
            # errors three times, which makes a dead crt.sh waste a minute.
            resp = requests.get(
                "https://crt.sh/",
                params={"q": keyword, "output": "json", "exclude": "expired", "deduplicate": "Y"},
                timeout=timeout,
                headers={**_headers(), "Accept": "application/json"},
                proxies=proxies,
            )
            if resp.status_code < 500:
                break
            last_error = f"crt: HTTP {resp.status_code}"
        except requests.RequestException as exc:
            last_error = f"crt: {str(exc)[:80]}"
            resp = None
        if attempt == 0:
            time.sleep(1.5)
    if resp is None:
        return [], last_error or "crt: connection failed"
    if resp.status_code != 200:
        return [], _blocked("crt", f"HTTP {resp.status_code}") if resp.status_code in (403, 429) \
            else f"crt: HTTP {resp.status_code}"
    try:
        data = resp.json()
    except ValueError:
        return [], _blocked("crt", "invalid JSON (rate limited)") if _looks_blocked(resp.text, resp.status_code) \
            else "crt: invalid JSON"
    if not isinstance(data, list):
        return [], "crt: unexpected JSON"
    urls, seen = [], set()
    for row in data:
        for name in str(row.get("name_value", "")).splitlines():
            name = name.strip().lower().lstrip("*.")
            if not name or name in seen or "." not in name:
                continue
            seen.add(name)
            urls.append(f"https://{name}")
            if len(urls) >= limit:
                return urls, ""
    return urls, ""


def _target_from_query(query: str) -> str:
    """Pull a domain or TLD out of a query string ('' when there is none)."""
    text = (query or "").strip().lower()
    match = re.search(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", text)
    if match:
        return match.group(0)
    match = re.search(r"\.([a-z]{2,})\b", text)
    return match.group(1) if match else ""


_CC_INDEX_CACHE: dict[str, str] = {}


def _commoncrawl_index(session: requests.Session) -> str:
    """Newest Common Crawl index API URL (cached for the process)."""
    if _CC_INDEX_CACHE.get("url"):
        return _CC_INDEX_CACHE["url"]
    try:
        resp = session.get("https://index.commoncrawl.org/collinfo.json",
                           headers=_headers(), timeout=20)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                url = str(data[0].get("cdx-api") or "")
                if url:
                    _CC_INDEX_CACHE["url"] = url
                    return url
    except (requests.RequestException, ValueError):
        pass
    return ""


def search_commoncrawl(session: requests.Session, query: str, limit: int, region: str = "",
                       proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Common Crawl: the raw web index, including sites search engines delist."""
    target = _target_from_query(query)
    if not target:
        return [], "commoncrawl: write a domain/TLD (.ir, example.com)"
    index_url = _commoncrawl_index(session)
    if not index_url:
        return [], "commoncrawl: index list unreachable"
    limit = max(1, min(600, limit))
    params = {"output": "json", "fl": "url", "limit": limit}
    if "." in target:
        params["url"] = target
        params["matchType"] = "domain"
    else:
        params["url"] = f"*.{target}"
    try:
        resp = session.get(index_url, params=params, headers=_headers(), timeout=45)
    except requests.RequestException as exc:
        return [], f"commoncrawl: {str(exc)[:90]}"
    if resp.status_code == 404:
        return [], "commoncrawl: no captures"
    if resp.status_code in (403, 429):
        return [], _blocked("commoncrawl", f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        return [], f"commoncrawl: HTTP {resp.status_code}"
    urls, seen = [], set()
    for line in resp.text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        host = parse_host(str(row.get("url") or ""))
        if host and host not in seen:
            seen.add(host)
            urls.append(f"https://{host}")
            if len(urls) >= limit:
                break
    return urls, ("" if urls else "commoncrawl: no results")


def search_wayback(session: requests.Session, query: str, limit: int, region: str = "",
                   proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Wayback Machine: archived pages, including sites that vanished from search."""
    target = _target_from_query(query)
    if not target:
        return [], "wayback: write a domain/TLD (.ir, example.com)"
    limit = max(1, min(600, limit))
    params = {
        "output": "json",
        "fl": "original",
        "collapse": "urlkey",
        "filter": "statuscode:200",
        "limit": limit,
    }
    if "." in target:
        params["url"] = target
        params["matchType"] = "domain"
    else:
        params["url"] = f"*.{target}"
    try:
        resp = session.get("https://web.archive.org/cdx/search/cdx", params=params,
                           headers=_headers(), timeout=45)
    except requests.RequestException as exc:
        return [], f"wayback: {str(exc)[:90]}"
    if resp.status_code in (403, 429):
        return [], _blocked("wayback", f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        return [], f"wayback: HTTP {resp.status_code}"
    try:
        rows = resp.json()
    except ValueError:
        return [], "wayback: invalid JSON"
    urls, seen = [], set()
    for row in rows:
        url = row[0] if isinstance(row, list) and row else ""
        host = parse_host(str(url))
        if host and host not in seen:
            seen.add(host)
            urls.append(f"https://{host}")
            if len(urls) >= limit:
                break
    return urls, ("" if urls else "wayback: no results")


def search_ahmia(session: requests.Session, query: str, limit: int, region: str = "",
                 proxy: str = "", page: int = 0) -> tuple[list[str], str]:
    """Ahmia: Tor onion index - sites blocked from the normal web search."""
    try:
        resp = session.get("https://ahmia.fi/search/", params={"q": query},
                           headers=_headers(), timeout=25)
    except requests.RequestException as exc:
        return [], f"ahmia: {str(exc)[:90]}"
    if resp.status_code in (403, 429):
        return [], _blocked("ahmia", f"HTTP {resp.status_code}")
    if resp.status_code != 200:
        return [], f"ahmia: HTTP {resp.status_code}"
    soup = BeautifulSoup(resp.text, "html.parser")
    urls, seen = [], set()
    for a in soup.select("a[href]"):
        href = (a.get("href") or "").strip()
        if ".onion" not in href:
            continue
        if not href.startswith("http"):
            href = "http://" + href.lstrip("/")
        if href in seen:
            continue
        seen.add(href)
        urls.append(href)
        if len(urls) >= limit:
            break
    if urls:
        return urls, ""
    if _looks_blocked(resp.text, resp.status_code):
        return [], _blocked("ahmia", "browser check")
    return [], "ahmia: no results"


SEARCHERS = {
    "ddg": search_ddg,
    "bing": search_bing,
    "google": search_google,
    "yahoo": search_yahoo,
    "yandex": search_yandex,
    "baidu": search_baidu,
    "mojeek": search_mojeek,
    "seznam": search_seznam,
    "brave": search_brave,
    "ecosia": search_ecosia,
    "yep": search_yep,
    "marginalia": search_marginalia,
    "searx": search_searx,
    "wiby": search_wiby,
    "searchmysite": search_searchmysite,
    "mwmbl": search_mwmbl,
    "urlscan": search_urlscan,
    "crt": search_crt,
    "commoncrawl": search_commoncrawl,
    "wayback": search_wayback,
    "ahmia": search_ahmia,
}

# When an engine is blocked by a bot wall, query a compatible engine instead so
# the search still produces results. The first working alternative wins.
FALLBACKS = {
    "ecosia": ["bing"],          # Ecosia is Bing-powered
    "mojeek": ["marginalia", "ddg"],
    "searx": ["ddg"],           # SearXNG is a metasearch front-end
    "brave": ["bing"],
    "yep": ["bing"],
    "baidu": ["bing"],
    "yandex": ["ddg"],
    "google": ["ddg"],
    "yahoo": ["bing"],
    "seznam": ["bing"],
    "ddg": ["bing"],
    "bing": ["ddg"],
    "marginalia": ["ddg"],
}


def search(engine: str, query: str, limit: int, session: requests.Session | None = None,
           region: str = "", proxy: str = "") -> tuple[list[str], str]:
    """Call one engine once (used by tests / callers that manage proxies)."""
    fn = SEARCHERS.get(engine)
    if not fn:
        return [], f"unknown engine: {engine}"
    sess = session or session_for_proxy(proxy or None)
    try:
        return fn(sess, query, limit, region, proxy)
    except Exception as exc:  # pragma: no cover - network dependent
        return [], f"{engine}: {str(exc)[:100]}"


BATCHED_ENGINES = frozenset({"ddg", "bing", "google", "yahoo", "yandex", "mojeek", "urlscan",
                            "commoncrawl", "wayback"})


def _deep_collect(engine: str, fn, session, query: str, limit: int, region: str,
                  proxy: str, pages: int) -> tuple[list[str], str]:
    """Collect up to ``pages`` result pages, de-duplicating URLs."""
    pages = max(1, min(60, int(pages or 1)))
    if pages == 1:
        try:
            return fn(session, query, limit, region, proxy)
        except Exception as exc:
            return [], f"{engine}: {str(exc)[:100]}"

    if engine in BATCHED_ENGINES:
        # These engines walk pages internally, so one call with a bigger budget is enough.
        try:
            return fn(session, query, min(limit * pages, 600), region, proxy)
        except Exception as exc:
            return [], f"{engine}: {str(exc)[:100]}"

    urls: list[str] = []
    seen: set[str] = set()
    last_error = ""
    for page in range(pages):
        try:
            batch, err = fn(session, query, limit, region, proxy, page)
        except Exception as exc:
            batch, err = [], f"{engine}: {str(exc)[:100]}"
        if err and not batch:
            last_error = err
            break
        added = 0
        for url in batch:
            if url not in seen:
                seen.add(url)
                urls.append(url)
                added += 1
        if not batch or added == 0:
            break
        time.sleep(0.25)
    return urls, (last_error if not urls else "")


def search_with_failover(engine: str, query: str, limit: int, region: str = "",
                         pages: int = 1) -> tuple[list[str], str, str]:
    """Search directly, then rotate through the proxy pool until something answers.

    ``pages`` > 1 turns on deep search: paginate the engine (or ask ``ddgs`` for
    a bigger result budget) and de-duplicate everything.

    Returns ``(urls, error, proxy_used)``. A direct attempt happens first unless
    ``RESEARCHER_PROXY_ONLY=1``; blocked or connectivity errors trigger the pool.
    """
    fn = SEARCHERS.get(engine)
    if not fn:
        return [], f"unknown engine: {engine}", ""

    pages = max(1, min(60, int(pages or 1)))
    proxy_only = os.environ.get("RESEARCHER_PROXY_ONLY", "0") == "1"
    attempts = max(0, int(os.environ.get("RESEARCHER_PROXY_ATTEMPTS", "3") or 3))
    errors: list[str] = []
    pool = get_pool()

    if not proxy_only:
        urls, err = _deep_collect(engine, fn, session_for_proxy(None),
                                  query, limit, region, "", pages)
        if urls:
            return urls, "", ""
        if err:
            errors.append(err)

    tried: set[str] = set()
    last_proxy = ""
    proxy_pages = 1 if pages == 1 else min(pages, 10)
    for _ in range(attempts):
        proxy = pool.pick(exclude=tried)
        if not proxy:
            break
        tried.add(proxy)
        last_proxy = proxy
        started = time.time()
        urls, err = _deep_collect(engine, fn, session_for_proxy(proxy),
                                  query, limit, region, proxy, proxy_pages)
        elapsed = int((time.time() - started) * 1000)
        if urls:
            pool.report(proxy, True, latency_ms=elapsed)
            return urls, "", proxy
        pool.report(proxy, False, err, elapsed)
        if err:
            errors.append(err + " (via proxy)")

    error = errors[-1] if errors else f"{engine}: no results"
    if errors and os.environ.get("RESEARCHER_ENGINE_FALLBACK", "1") != "0":
        fallback_pages = 1 if pages == 1 else min(pages, 5)
        for alt in FALLBACKS.get(engine, []):
            if alt == engine or alt not in SEARCHERS:
                continue
            alt_urls, _alt_err = _deep_collect(alt, SEARCHERS[alt], session_for_proxy(None),
                                               query, limit, region, "", fallback_pages)
            if alt_urls:
                return alt_urls, "", f"fallback: {alt}"
    return [], error, last_proxy


def expand_keywords(text: str, expand: bool = False) -> list[str]:
    """Split a textarea into queries. Optionally add category modifiers."""
    raw = [q.strip() for q in text.replace("\n", ",").split(",") if q.strip()]
    if not expand:
        return raw[:25]
    modifiers = ["forum", "directory", "shop", "community", "list"]
    queries: list[str] = []
    for q in raw[:8]:
        queries.append(q)
        for mod in modifiers:
            queries.append(f"{q} {mod}")
    return queries[:40]


def dedupe_domains(domains: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Domains arrive as (url, host); keep the first URL per host and drop junk."""
    seen, out = set(), []
    for url, host in domains:
        host = parse_host(host or url)
        if not host or host in seen or is_junk(url):
            continue
        seen.add(host)
        out.append((url, host))
    return out


# Backwards-compatible alias (older imports used ``dedupe``).
def dedupe(domains: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return dedupe_domains(domains)


# ------------------------------------------------------------------ dorks
# Query patterns security researchers use to find exposed endpoints and
# misconfigurations: inurl:, intitle:, intext:, filetype:, ext:, site:.
DORK_PRESETS = [
    ("parameter URLs", "inurl:php?id="),
    ("admin pages", "inurl:admin.php"),
    ("open directories", 'intitle:"index of"'),
    ("git config", "inurl:.git/config"),
    ("wp-config", "inurl:wp-config.php"),
    ("env files", 'inurl:/.env "DB_PASSWORD"'),
    ("phpinfo", 'intitle:"phpinfo()"'),
    ("sql dumps", 'filetype:sql "INSERT INTO"'),
]

_DORK_ENGINE_HOSTS = {
    "ddg": "duckduckgo.com", "bing": "bing.com", "google": "google.",
    "yahoo": "yahoo.com", "yandex": "yandex.", "baidu": "baidu.com",
    "mojeek": "mojeek.com", "seznam": "seznam.cz", "brave": "search.brave.com",
    "ecosia": "ecosia.org", "yep": "yep.com", "marginalia": "marginalia.nu",
    "wiby": "wiby.me", "searchmysite": "searchmysite.net", "mwmbl": "mwmbl.org",
    "searx": "searx", "urlscan": "urlscan.io", "crt": "crt.sh",
    "commoncrawl": "commoncrawl.org", "wayback": "archive.org", "ahmia": "ahmia.fi",
}


def _dork_keep(url: str, engine: str) -> bool:
    """Keep full result URLs (with query strings) but drop engine self-links."""
    low = (url or "").strip().lower()
    if not low.startswith(("http://", "https://")):
        return False
    host = parse_host(low)
    if not host or "." not in host:
        return False
    root, _suffix = split_domain(host)
    if root in JUNK_HOSTS:
        return False
    own = _DORK_ENGINE_HOSTS.get(engine, "")
    if own and own in host:
        return False
    return True


def dork_search(query: str, engines: list[str], limit: int = 20,
                region: str = "wt-wt", pages: int = 1) -> tuple[list[str], list[dict]]:
    """Run one dork query on several engines at once, keeping full URLs.

    Unlike ``collect_candidates`` this stores nothing and de-duplicates by full
    URL, not by host: a dork such as ``inurl:php?id=`` returns many pages on
    many hosts, and the exact URL is the interesting part.

    ``pages`` paginates each engine (deep dork search), ``region`` picks the
    result country, and blocked engines are retried through the proxy pool by
    ``search_with_failover``.

    Returns ``(urls, errors)`` where errors is a list of
    ``{"engine": ..., "error": ...}``.
    """
    query = (query or "").strip()
    if not query:
        return [], []
    engines = [e for e in engines if e in SEARCHERS] or ["ddg"]
    limit = max(1, min(100, int(limit or 20)))
    pages = max(1, min(50, int(pages or 1)))
    region = region or "wt-wt"
    urls: list[str] = []
    seen: set[str] = set()
    errors: list[dict] = []

    def run(engine: str):
        found, err, _used = search_with_failover(engine, query, limit,
                                                 region=region, pages=pages)
        return engine, found, err

    with ThreadPoolExecutor(max_workers=min(16, max(1, len(engines)))) as pool:
        futures = [pool.submit(run, engine) for engine in engines]
        for fut in as_completed(futures):
            try:
                engine, found, err = fut.result()
            except Exception as exc:  # pragma: no cover - network dependent
                errors.append({"engine": "?", "error": str(exc)[:120]})
                continue
            if err and not found:
                errors.append({"engine": engine, "error": err})
                continue
            for url in found:
                key = url.split("#", 1)[0].rstrip("/").lower()
                if key in seen or not _dork_keep(url, engine):
                    continue
                seen.add(key)
                urls.append(url)
    return urls, errors
