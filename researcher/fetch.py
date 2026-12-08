"""Polite HTTP fetching with retries, size limits and robots.txt support."""

from __future__ import annotations

import os
import random
import socket
import threading
import time
import urllib.robotparser
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
]

BOT_UA = "ResearcherBot/1.0 (+defensive OSINT research)"

MAX_BYTES = 1_500_000
TIMEOUT = 14

_respect_robots = os.environ.get("RESPECT_ROBOTS", "1") != "0"
_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_robots_lock = threading.Lock()

try:
    from .proxies import get_pool
except Exception:  # pragma: no cover - circular import safety
    get_pool = None

_session_cache: dict[str, requests.Session] = {}
_session_lock = threading.Lock()

# Retry a blocked/timeout page through a proxy when one is configured.
_FETCH_PROXY_FALLBACK = os.environ.get("RESEARCHER_FETCH_PROXY_FALLBACK", "1") != "0"
# Crawl every page through a proxy (slower, uses the pool quickly).
_FETCH_PROXY_ALWAYS = os.environ.get("RESEARCHER_FETCH_PROXY_ALWAYS", "0") == "1"


def _session(proxy: str | None = None) -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=2,
        connect=1,
        read=1,
        backoff_factor=0.4,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "POST"),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=32, pool_maxsize=64)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    if proxy:
        s.proxies.update({"http": proxy, "https": proxy})
    s.headers.update({
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    })
    return s


def session_for_proxy(proxy: str | None = None) -> requests.Session:
    """Reuse one keep-alive session per proxy (direct traffic uses the ``""`` key)."""
    key = proxy or ""
    with _session_lock:
        sess = _session_cache.get(key)
        if sess is None:
            sess = _session(proxy)
            _session_cache[key] = sess
        return sess


def _pool():
    if get_pool is None:
        return None
    try:
        return get_pool()
    except Exception:
        return None


def robots_allowed(url: str) -> bool:
    """Check robots.txt once per host. Network errors are treated as allowed."""
    if not _respect_robots:
        return True
    try:
        root = "{0.scheme}://{0.netloc}".format(requests.utils.urlparse(url))
    except Exception:
        return True
    with _robots_lock:
        if root in _robots_cache:
            rp = _robots_cache[root]
        else:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(urljoin(root, "/robots.txt"))
            try:
                rp.read()
            except Exception:
                rp = None
            _robots_cache[root] = rp
    if rp is None:
        return True
    try:
        return rp.can_fetch(BOT_UA, url)
    except Exception:
        return True


def resolve_ip(host: str) -> str:
    try:
        return socket.gethostbyname(host)
    except Exception:
        return ""


def _fetch_once(s: requests.Session, url: str) -> dict:
    result = {
        "ok": False,
        "status": 0,
        "url": url,
        "final_url": url,
        "html": "",
        "server": "",
        "content_type": "",
        "error": "",
        "proxy": str(getattr(s, "_researcher_proxy", "") or ""),
    }
    try:
        resp = s.get(url, timeout=TIMEOUT, allow_redirects=True, stream=True)
        result["status"] = resp.status_code
        result["final_url"] = resp.url
        result["server"] = resp.headers.get("Server", "")[:120]
        result["content_type"] = resp.headers.get("Content-Type", "")
        ctype = result["content_type"].lower()
        if resp.status_code >= 400:
            result["error"] = f"HTTP {resp.status_code}"
            resp.close()
            return result
        if ctype and "html" not in ctype and "xml" not in ctype and "text" not in ctype:
            result["error"] = f"not HTML ({ctype.split(';')[0]})"
            resp.close()
            return result

        chunks, size = [], 0
        for chunk in resp.iter_content(16384):
            chunks.append(chunk)
            size += len(chunk)
            if size >= MAX_BYTES:
                break
        resp.close()

        raw = b"".join(chunks)
        encoding = resp.encoding
        if not encoding or encoding.lower() == "iso-8859-1":
            try:
                from charset_normalizer import from_bytes

                best = from_bytes(raw).best()
                encoding = best.encoding if best else "utf-8"
            except Exception:
                encoding = "utf-8"
        try:
            result["html"] = raw.decode(encoding, errors="replace")
        except (LookupError, TypeError):
            result["html"] = raw.decode("utf-8", errors="replace")
        result["ok"] = True
    except requests.exceptions.SSLError:
        # Some research targets have broken certificates; retry once ignoring TLS.
        try:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            resp = s.get(url, timeout=TIMEOUT, verify=False, allow_redirects=True)
            result["status"] = resp.status_code
            result["final_url"] = resp.url
            result["html"] = resp.text[:MAX_BYTES]
            result["ok"] = resp.status_code < 400
        except Exception as exc:  # pragma: no cover - network dependent
            result["error"] = f"TLS: {exc}"
    except requests.exceptions.Timeout:
        result["error"] = "timeout"
    except requests.exceptions.TooManyRedirects:
        result["error"] = "too many redirects"
    except requests.exceptions.ConnectionError as exc:
        result["error"] = f"connection: {str(exc)[:120]}"
    except Exception as exc:  # pragma: no cover - network dependent
        result["error"] = str(exc)[:160]
    return result


def fetch(url: str, session: requests.Session | None = None) -> dict:
    """Fetch one URL, transparently retrying through the proxy pool when useful."""
    pool = _pool()
    proxy = None
    if _FETCH_PROXY_ALWAYS and pool is not None:
        proxy = pool.pick()
    s = session or session_for_proxy(proxy)
    if proxy:
        setattr(s, "_researcher_proxy", proxy)

    result = _fetch_once(s, url)
    if result["ok"]:
        return result

    blocked = result["status"] in (403, 429) or "timeout" in result["error"] or \
        "connection" in result["error"] or "reset" in result["error"].lower()
    if not blocked or not _FETCH_PROXY_FALLBACK or pool is None or proxy:
        return result

    retry_proxy = pool.pick()
    if not retry_proxy:
        return result
    started = time.time()
    retry_session = session_for_proxy(retry_proxy)
    setattr(retry_session, "_researcher_proxy", retry_proxy)
    retried = _fetch_once(retry_session, url)
    if retried["ok"]:
        pool.report(retry_proxy, True, latency_ms=int((time.time() - started) * 1000))
        return retried
    pool.report(retry_proxy, False, retried["error"], int((time.time() - started) * 1000))
    return result
