"""Small helpers shared by the crawler and the panel."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import tldextract

# Use the snapshot bundled with tldextract so the tool also works offline.
_extract = tldextract.TLDExtract(suffix_list_urls=())

# URLs we never want to store: assets, share widgets, trackers, search engines.
JUNK_HOSTS = {
    "google.com", "googleapis.com", "gstatic.com", "youtube.com", "youtu.be",
    "facebook.com", "fb.com", "twitter.com", "x.com", "instagram.com",
    "linkedin.com", "pinterest.com", "t.me", "telegram.me", "whatsapp.com",
    "w3.org", "schema.org", "wordpress.org", "wordpress.com", "gmpg.org",
    "creativecommons.org", "archive.org", "web.archive.org", "duckduckgo.com",
    "bing.com", "microsoft.com", "mojeek.com", "searx.be", "startpage.com",
    "cloudflare.com", "amazonaws.com", "cloudfront.net", "gmail.com",
    "apple.com", "adobe.com", "mozilla.org", "wikipedia.org", "wikimedia.org",
    "jquery.com", "bootstrapcdn.com", "jsdelivr.net", "unpkg.com",
    "doubleclick.net", "googletagmanager.com", "google-analytics.com",
}

JUNK_LABELS = {
    "youtube", "google", "googleapis", "facebook", "twitter", "instagram",
    "linkedin", "reddit", "pinterest", "tiktok", "amazon", "microsoft",
    "apple", "wikipedia", "wikimedia", "blogspot", "wordpress", "medium",
    "cloudflare", "akamai", "doubleclick",
    # DNS / hosting infrastructure, not real websites
    "autoconfig", "autodiscover", "cpanel", "cpcalendars", "cpcontacts",
    "webdisk", "webmail", "whm", "ns1", "ns2", "ns3", "ns4", "smtp", "imap",
}

JUNK_TLDS = {"zip", "mov", "js", "css", "png", "jpg", "jpeg", "gif", "svg", "ico",
             "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "mp4", "mp3",
             "webp", "woff", "woff2", "ttf", "eot", "json", "xml", "txt", "gz",
             "exe", "msi", "apk", "dmg", "iso", "bin", "rar", "7z"}

JUNK_PATH_PARTS = (
    "/search?", "/share", "utm_", "?q=", "/login?", "/signin", "/cdn-cgi/",
    "/wp-json/", "/feed/", ".rss", "javascript:", "mailto:",
)

# Blog / archive / category listing pages. They are not real content pages:
# they only repeat links to other pages.
LIST_PATH_PARTS = (
    "/page/", "/paged/", "?page=", "&page=", "?paged=", "&paged=",
    "/category/", "/categories/", "/tag/", "/tags/", "/archive/", "/archives/",
    "/author/", "/blog/page", "/index/", "/posts?page",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_host(url: str) -> str:
    """Return a clean lowercase hostname for a URL ('' when invalid)."""
    if not url:
        return ""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        if "." not in url.split("/")[0]:
            return ""
        url = "https://" + url
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return ""
    return clean_host(host)


def clean_host(host: str) -> str:
    host = (host or "").strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def split_domain(host: str) -> tuple[str, str]:
    """Return (root_domain, suffix) for a hostname."""
    ext = _extract(host)
    root = ".".join(p for p in (ext.domain, ext.suffix) if p)
    return root or host, ext.suffix


def is_junk(url: str) -> bool:
    low = (url or "").lower()
    if not low.startswith(("http://", "https://")):
        return True
    if any(part in low for part in JUNK_PATH_PARTS):
        return True
    host = parse_host(low)
    if not host:
        return True
    root, suffix = split_domain(host)
    if suffix in JUNK_TLDS:
        return True
    if root in JUNK_HOSTS or host in JUNK_HOSTS:
        return True
    if set(host.split(".")) & JUNK_LABELS:
        return True
    # Skip hosts with no dot at all (localhost etc.) and IP-only questions.
    if "." not in host:
        return True
    return False


def is_list_page(url: str) -> bool:
    """True for blog / archive / category listing pages (not real content)."""
    low = (url or "").lower()
    return any(part in low for part in LIST_PATH_PARTS)


def tidy_text(text: str, limit: int = 400) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    return text


def slug(text: str, limit: int = 40) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return text[:limit] or "item"
