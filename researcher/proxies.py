"""Proxy pool with rotation, health tracking and simple persistence.

Sources, in order:
  1. ``RESEARCHER_PROXIES`` environment variable (comma / space / newline separated)
  2. ``proxies.txt`` next to the project root (one proxy per line, ``#`` comments)
  3. ``HTTP_PROXY`` / ``HTTPS_PROXY`` / ``ALL_PROXY`` as a last resort

Accepted formats::

    host:port
    host:port:user:pass
    user:pass@host:port
    http://host:port
    http://user:pass@host:port
    socks5://user:pass@host:port

The pool is intentionally dependency-light: it only needs ``requests`` (and
``PySocks`` for SOCKS proxies).  Health state (successes, failures, latency)
is written to ``proxies.json`` so the panel keeps showing useful numbers after
a restart.
"""

from __future__ import annotations

import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

import requests

if getattr(sys, "frozen", False):
    # One-file executable: proxies live next to the exe, not in the temp bundle.
    PROJECT_ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _proxy_file() -> str:
    return os.environ.get("RESEARCHER_PROXY_FILE") or os.path.join(PROJECT_ROOT, "proxies.txt")


def _state_file() -> str:
    path = _proxy_file()
    base, _ = os.path.splitext(path)
    return base + ".json"


def _split(raw: str) -> list[str]:
    return [part.strip() for part in raw.replace("\r", "\n").replace(",", "\n").split("\n")
            if part.strip()]


def _normalize(raw: str) -> str:
    """Turn the common proxy formats into a scheme://host:port URL."""
    raw = (raw or "").strip()
    if not raw or raw.startswith("#"):
        return ""
    if raw.startswith("//"):
        raw = "http:" + raw
    low = raw.lower()
    if not low.startswith(("http://", "https://", "socks4://", "socks5://", "socks5h://")):
        # host:port:user:pass (the classic "ip:port:user:pass" list format)
        parts = raw.split(":")
        if len(parts) == 4:
            host, port, user, password = parts
            raw = f"http://{user}:{password}@{host}:{port}"
        elif "@" in raw:
            raw = "http://" + raw
        elif len(parts) == 2 and parts[1].isdigit():
            raw = "http://" + raw
        elif len(parts) >= 3 and parts[1].isdigit() and not parts[2].isdigit():
            # ip:port:Country rows from some public lists
            raw = f"http://{parts[0]}:{parts[1]}"
        else:
            return ""
    try:
        parsed = urlsplit(raw)
        if not parsed.hostname:
            return ""
        if parsed.port is None:
            return ""
    except ValueError:
        return ""
    return raw


def _load_file(path: str) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return [line.strip() for line in handle if line.strip() and not line.lstrip().startswith("#")]
    except OSError:
        return []


def _save_file(path: str, lines: list[str]) -> None:
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# one proxy per line: http://user:pass@host:port  or  host:port\n")
            handle.write("\n".join(lines))
            handle.write("\n")
    except OSError:
        pass


@dataclass
class ProxyEntry:
    url: str
    enabled: bool = True
    successes: int = 0
    failures: int = 0
    strikes: int = 0
    last_error: str = ""
    latency_ms: int = 0
    last_checked: str = ""
    added_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))

    def public(self) -> dict:
        """Never leak credentials in the panel."""
        shown = self.url
        try:
            parts = urlsplit(self.url)
            if parts.username or parts.password:
                host = f"{parts.hostname}:{parts.port}"
                shown = f"{parts.scheme}://***@{host}"
        except ValueError:
            pass
        return {
            "url": shown,
            "enabled": self.enabled,
            "successes": self.successes,
            "failures": self.failures,
            "strikes": self.strikes,
            "last_error": self.last_error,
            "latency_ms": self.latency_ms,
            "last_checked": self.last_checked,
            "score": self.successes - self.failures * 2,
        }


class ProxyPool:
    """Thread-safe round-robin pool with cooldowns for failing proxies."""

    def __init__(self, path: str | None = None):
        self._path = path or _proxy_file()
        self._state_path = _state_file() if path is None else os.path.splitext(path)[0] + ".json"
        self._lock = threading.Lock()
        self._entries: dict[str, ProxyEntry] = {}
        self._order: list[str] = []
        self._cursor = 0
        self._cooldown: dict[str, float] = {}
        self._loaded = 0.0
        self.reload(force=True)

    # ------------------------------------------------------------------ loading
    def reload(self, force: bool = False) -> None:
        if not force and time.time() - self._loaded < 30:
            return
        candidates: list[str] = []
        candidates.extend(_split(os.environ.get("RESEARCHER_PROXIES", "")))
        candidates.extend(_load_file(self._path))
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY",
                    "https_proxy", "http_proxy", "all_proxy"):
            if os.environ.get(key):
                candidates.append(os.environ[key])

        normalized: list[str] = []
        for raw in candidates:
            url = _normalize(raw)
            if url and url not in normalized:
                normalized.append(url)

        state = {}
        try:
            with open(self._state_path, "r", encoding="utf-8") as handle:
                state = {row["url"]: row for row in json.load(handle) if "url" in row}
        except (OSError, ValueError):
            state = {}

        with self._lock:
            entries: dict[str, ProxyEntry] = {}
            order: list[str] = []
            for url in normalized:
                saved = state.get(url, {})
                entry = ProxyEntry(url=url)
                for key in ("enabled", "successes", "failures", "strikes", "last_error",
                            "latency_ms", "last_checked", "added_at"):
                    if key in saved:
                        setattr(entry, key, saved[key])
                entries[url] = entry
                order.append(url)
            self._entries = entries
            self._order = order
            self._loaded = time.time()

    def _persist(self) -> None:
        with self._lock:
            rows = [asdict(entry) for entry in self._entries.values()]
        try:
            with open(self._state_path, "w", encoding="utf-8") as handle:
                json.dump(rows, handle, indent=1)
        except OSError:
            pass

    # ------------------------------------------------------------------- querying
    def configured(self) -> bool:
        self.reload()
        with self._lock:
            return bool(self._entries)

    def urls(self) -> list[str]:
        with self._lock:
            return [url for url in self._order if self._entries[url].enabled]

    def stats(self) -> list[dict]:
        with self._lock:
            rows = [self._entries[url].public() for url in self._order]
        now = time.time()
        for row in rows:
            raw = self._raw_for_public(row["url"])
            row["cooldown"] = max(0, int(self._cooldown.get(raw, 0) - now))
        return rows

    def _raw_for_public(self, shown: str) -> str:
        with self._lock:
            for url, entry in self._entries.items():
                if entry.public()["url"] == shown:
                    return url
        return shown

    def pick(self, exclude: set[str] | None = None) -> str | None:
        """Return the next healthy proxy, round-robin. ``None`` means direct."""
        self.reload()
        exclude = exclude or set()
        now = time.time()
        with self._lock:
            usable = [
                url for url in self._order
                if url not in exclude
                and self._entries[url].enabled
                and self._cooldown.get(url, 0) <= now
            ]
            if not usable:
                # Everything is cooling down: use the one with the earliest cooldown.
                cooled = [url for url in self._order if url not in exclude and self._entries[url].enabled]
                if not cooled:
                    return None
                usable = [min(cooled, key=lambda url: self._cooldown.get(url, 0))]
            url = usable[self._cursor % len(usable)]
            self._cursor += 1
            return url

    # ------------------------------------------------------------------ feedback
    def report(self, url: str, ok: bool, error: str = "", latency_ms: int = 0) -> None:
        if not url:
            return
        removed = False
        with self._lock:
            entry = self._entries.get(url)
            if entry is None:
                return
            entry.last_checked = time.strftime("%Y-%m-%dT%H:%M:%S")
            if ok:
                entry.successes += 1
                entry.strikes = 0
                entry.last_error = ""
                entry.latency_ms = int(latency_ms) or entry.latency_ms
                self._cooldown.pop(url, None)
            else:
                entry.failures += 1
                entry.strikes += 1
                entry.last_error = (error or "failed")[:140]
                entry.latency_ms = int(latency_ms) or entry.latency_ms
                # Exponential-ish cooldown: 30s, 60s, 120s ... capped at 10 min.
                seconds = min(600, 30 * (2 ** min(entry.failures - 1, 4)))
                self._cooldown[url] = time.time() + seconds
                max_fails = max(1, int(os.environ.get("RESEARCHER_PROXY_MAX_FAILS", "2") or 2))
                if entry.strikes >= max_fails:
                    # Dead proxy: drop it from the pool and from proxies.txt.
                    self._entries.pop(url, None)
                    self._order = [item for item in self._order if item != url]
                    self._cooldown.pop(url, None)
                    removed = True
        if removed:
            self._save_source()
        self._persist()

    # -------------------------------------------------------------------- manage
    def add(self, raw: str) -> tuple[bool, str]:
        url = _normalize(raw)
        if not url:
            return False, "not a valid proxy (use host:port or http://user:pass@host:port)"
        self.reload()
        with self._lock:
            if url in self._entries:
                self._entries[url].enabled = True
                return False, "proxy already in the pool (re-enabled)"
            self._entries[url] = ProxyEntry(url=url)
            self._order.append(url)
        self._save_source()
        self._persist()
        return True, "proxy added"

    def remove(self, raw: str) -> bool:
        url = _normalize(raw)
        with self._lock:
            if url not in self._entries:
                return False
            self._entries.pop(url, None)
            self._order = [item for item in self._order if item != url]
            self._cooldown.pop(url, None)
        self._save_source()
        self._persist()
        return True

    def set_enabled(self, raw: str, enabled: bool) -> bool:
        url = _normalize(raw)
        with self._lock:
            entry = self._entries.get(url)
            if entry is None:
                return False
            entry.enabled = bool(enabled)
            if enabled:
                self._cooldown.pop(url, None)
        self._save_source()
        self._persist()
        return True

    def _save_source(self) -> None:
        with self._lock:
            urls = list(self._order)
        _save_file(self._path, urls)

    # ------------------------------------------------------------------ helpers
    def mark_from_result(self, raw: str, ok: bool, error: str = "", latency_ms: int = 0) -> None:
        self.report(_normalize(raw) or raw, ok, error, latency_ms)


_pool: ProxyPool | None = None
_pool_lock = threading.Lock()


def get_pool() -> ProxyPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ProxyPool()
        return _pool


# --------------------------------------------------------------------- testing
TEST_ENDPOINTS = [
    ("https://api.ipify.org", {"format": "json"}, "ip"),
    ("https://api.myip.com", None, "ip"),
]


def test_proxy(url: str, timeout: int = 8) -> dict:
    """Check one proxy against tiny JSON echo endpoints."""
    started = time.time()
    last_error = ""
    for endpoint, params, key in TEST_ENDPOINTS:
        try:
            resp = requests.get(
                endpoint,
                params=params,
                proxies={"http": url, "https": url},
                timeout=timeout,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            elapsed = int((time.time() - started) * 1000)
            if resp.status_code != 200:
                last_error = f"HTTP {resp.status_code}"
                continue
            try:
                ip = str(resp.json().get(key, ""))
            except ValueError:
                ip = resp.text.strip()[:60]
            if ip:
                return {"ok": True, "ip": ip, "latency_ms": elapsed, "error": ""}
            last_error = "empty IP response"
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:100]}"
    return {
        "ok": False,
        "ip": "",
        "latency_ms": int((time.time() - started) * 1000),
        "error": last_error or "failed",
    }


PUBLIC_LISTS = [
    # (url, default scheme for rows that are just ip:port)
    ("https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&protocol=http&proxy_format=protocolipport&format=text", "http"),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt", "http"),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt", "socks5"),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt", "http"),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt", "socks5"),
    ("https://api.openproxylist.xyz/http.txt", "http"),
    ("https://proxyspace.pro/http.txt", "http"),
    ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt", "socks5"),
    ("https://www.proxy-list.download/api/v1/get?type=http", "http"),
    ("https://www.proxy-list.download/api/v1/get?type=socks5", "socks5"),
    ("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt", "http"),
    ("https://raw.githubusercontent.com/mmpx12/proxy-list/master/http.txt", "http"),
    ("https://raw.githubusercontent.com/rdavydov/proxy-list/main/proxies/http.txt", "http"),
    ("https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt", "socks5"),
    ("https://raw.githubusercontent.com/zloi-user/hideip.me/main/https.txt", "http"),
    ("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/http.txt", "http"),
]


def _parse_proxy_line(line: str, scheme: str) -> str:
    line = line.strip()
    if not line or line.startswith("#"):
        return ""
    if "://" in line:
        return _normalize(line.split()[0])
    parts = line.split(":")
    if len(parts) == 2:
        return _normalize(f"{scheme}://{line}")
    # ip:port:Country or other extra columns -> keep host:port
    return _normalize(line) or _normalize(f"{scheme}://{parts[0]}:{parts[1]}")


def fetch_public_proxies(limit: int = 2000) -> tuple[list[str], list[str]]:
    """Download free proxy lists in parallel. Returns ``(proxies, errors)``.

    Sources are merged round-robin so one big list cannot fill the whole quota
    with a single protocol.
    """
    errors: list[str] = []

    def grab(source: tuple[str, str]) -> tuple[list[str], str]:
        url, scheme = source
        host = url.split("/")[2]
        try:
            resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException as exc:
            return [], f"{host}: {str(exc)[:80]}"
        if resp.status_code != 200:
            return [], f"{host}: HTTP {resp.status_code}"
        rows: list[str] = []
        seen_here: set[str] = set()
        for line in _split(resp.text):
            proxy = _parse_proxy_line(line, scheme)
            if proxy and proxy not in seen_here:
                seen_here.add(proxy)
                rows.append(proxy)
        if not rows:
            return [], f"{host}: no usable rows"
        return rows, ""

    lists: list[list[str]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(PUBLIC_LISTS))) as executor:
        for rows, err in executor.map(grab, PUBLIC_LISTS):
            if err:
                errors.append(err)
            if rows:
                lists.append(rows)

    found: list[str] = []
    seen: set[str] = set()
    index = 0
    while len(found) < limit and any(index < len(rows) for rows in lists):
        for rows in lists:
            if index < len(rows) and len(found) < limit:
                proxy = rows[index]
                if proxy not in seen:
                    seen.add(proxy)
                    found.append(proxy)
        index += 1
    if not found:
        errors.append("no proxies found in the public lists")
    return found[:limit], errors


def random_proxy(pool: ProxyPool | None = None) -> str | None:
    pool = pool or get_pool()
    urls = pool.urls()
    return random.choice(urls) if urls else None
