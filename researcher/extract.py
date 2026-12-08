"""Turn raw HTML into title, tagline, description, language and detection signals."""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup
from langdetect import DetectorFactory, LangDetectException, detect

from .util import tidy_text

DetectorFactory.seed = 0

META_KEYS = [
    ("property", "og:description"),
    ("name", "description"),
    ("name", "twitter:description"),
    ("property", "twitter:description"),
    ("name", "abstract"),
    ("itemprop", "description"),
]

# Script / markup fingerprints used by the classifier.
TECH_PATTERNS = {
    "discourse": r"discourse",
    "xenforo": r"xenforo",
    "vbulletin": r"vbulletin",
    "phpbb": r"phpbb",
    "flarum": r"flarum",
    "mybb": r"mybb",
    "invision": r"invisioncommunity|ipsfocus",
    "nodebb": r"nodebb",
    "shopify": r"cdn\.shopify\.com|shopify",
    "woocommerce": r"woocommerce",
    "magento": r"magento|mage/cookies",
    "prestashop": r"prestashop",
    "opencart": r"opencart",
    "bigcommerce": r"bigcommerce",
    "squarespace": r"squarespace",
    "wix": r"wix\.com|wixstatic",
    "wordpress": r"wp-content|wp-includes|wordpress",
    "ghost": r"ghost\.org|ghost-url",
    "drupal": r"drupal",
    "joomla": r"joomla",
    "mediawiki": r"mediawiki|mw-content",
    "gitbook": r"gitbook",
    "docusaurus": r"docusaurus",
    "mkdocs": r"mkdocs",
    "readthedocs": r"readthedocs",
    "nextjs": r"__next_data__|/_next/",
    "cloudflare": r"cloudflare",
    "recaptcha": r"recaptcha|hcaptcha",
    "stripe": r"stripe\.com",
    "paypal": r"paypal",
}

CYBER_TERMS = [
    "cyber", "security", "infosec", "hacking", "hacker", "pentest",
    "penetration testing", "red team", "blue team", "purple team", "malware",
    "exploit", "vulnerability", "cve", "0day", "zero-day", "ransomware",
    "phishing", "threat intel", "threat intelligence", "osint", "forensics",
    "reverse engineering", "bug bounty", "ctf", "capture the flag", "siem",
    "soc", "ddos", "botnet", "spyware", "keylogger", "dark web", "darkweb",
    "leak", "breach", "credential", "wireless", "lockpicking", "opsec",
    "privacy", "encryption", "cryptography", "hardening", "sans", "mitre",
    "attack surface", "recon", "reconnaissance", "c2", "command and control",
]


def _meta(soup: BeautifulSoup, key: str, value: str) -> str:
    tag = soup.find("meta", attrs={key: value})
    return tidy_text(tag.get("content", ""), 400) if tag and tag.get("content") else ""


def _clean_title(raw: str, host: str) -> str:
    raw = tidy_text(raw, 200)
    if not raw:
        return ""
    brand = host.split(".")[0].replace("-", " ")
    parts = re.split(r"\s*[\|\-\u2013\u2014\u00b7\u2022:]{1,2}\s*", raw)
    if len(parts) > 1:
        parts = [p for p in parts if p]
        # Drop fragments that are just the brand name.
        keep = [p for p in parts if brand and brand.lower() not in p.lower()]
        if keep:
            return tidy_text(max(keep, key=len), 200)
    return raw


BOILERPLATE = re.compile(
    r"^(showing\s+\d|sorted by|page\s+\d+\s+of|results?\s+\d+|your cart|we use cookies|"
    r"this site uses|skip to|menu$|home$|search results)",
    re.I,
)


def _hero_paragraph(soup: BeautifulSoup) -> str:
    for p in soup.find_all("p", limit=20):
        text = tidy_text(p.get_text(" "), 220)
        if not (30 <= len(text) <= 200):
            continue
        if BOILERPLATE.search(text):
            continue
        return text
    return ""


def _language(soup: BeautifulSoup, headers_lang: str, text: str) -> str:
    if headers_lang:
        code = headers_lang.split(",")[0].split(";")[0].strip().lower()
        if 2 <= len(code) <= 5:
            return code.split("-")[0]
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        code = str(html_tag.get("lang")).strip().lower()
        return code.split("-")[0][:8]
    sample = text[:1200]
    if len(sample) >= 60:
        try:
            return detect(sample)
        except LangDetectException:
            pass
    return ""


def extract(html: str, final_url: str, server: str = "", content_type: str = "") -> dict:
    soup = BeautifulSoup(html or "", "html.parser")

    title_tag = soup.find("title")
    title = _clean_title(title_tag.get_text() if title_tag else "", final_url.split("/")[2] if "//" in final_url else "")

    generator = ""
    gen = soup.find("meta", attrs={"name": "generator"})
    if gen and gen.get("content"):
        generator = tidy_text(gen.get("content"), 120)

    tagline = ""
    for attr, value in META_KEYS:
        tagline = _meta(soup, attr, value)
        if tagline:
            break
    description = _meta(soup, "name", "description") or tagline
    if not tagline:
        tagline = _clean_title(title, "")

    # Visible text sample, scripts/styles removed.
    for bad in soup(["script", "style", "noscript", "svg"]):
        bad.decompose()
    body = soup.body or soup
    visible = tidy_text(body.get_text(" ", strip=True), 6000)

    if not tagline or len(tagline) < 25:
        hero = _hero_paragraph(soup)
        if hero:
            tagline = hero

    # http-equiv content-language fallback
    header_lang = ""
    cl = soup.find("meta", attrs={"http-equiv": re.compile("content-language", re.I)})
    if cl and cl.get("content"):
        header_lang = cl.get("content")

    haystack = " ".join([
        final_url.lower(), title.lower(), tagline.lower(), description.lower(),
        generator.lower(), " ".join(soup.get_text(" ", strip=True)[:3000].lower().split()),
    ])

    tech = []
    for name, pattern in TECH_PATTERNS.items():
        if re.search(pattern, haystack, re.I):
            tech.append(name)
    if generator:
        for token in re.split(r"[\s/;,]+", generator.lower()):
            if token and token not in tech and len(token) > 2:
                tech.append(token)

    cyber_hits = sorted({term for term in CYBER_TERMS if re.search(rf"\b{re.escape(term)}\b", haystack)})
    meta_keywords = _meta(soup, "name", "keywords")

    forms = len(soup.find_all("form"))
    links = len(soup.find_all("a", href=True))
    has_cart = bool(re.search(r"add to cart|add-to-cart|checkout|basket|shopping cart|buy now|order now|shopping bag", haystack))
    has_price = bool(re.search(r"[$€£]\s?\d", visible))
    has_login = bool(re.search(r"sign in|log in|login|register|create account", haystack))
    has_thread = bool(re.search(r"thread|topic|reply|post a reply|last post|unread", haystack))

    language = _language(soup, header_lang, visible)

    signals = {
        "tech": tech[:15],
        "cyber_terms": cyber_hits[:25],
        "cyber_hits": len(cyber_hits),
        "forms": forms,
        "links": links,
        "has_cart": has_cart,
        "has_price": has_price,
        "has_login": has_login,
        "has_thread": has_thread,
        "meta_keywords": meta_keywords,
        "words": len(visible.split()),
        "content_type": content_type,
    }

    return {
        "title": title,
        "tagline": tidy_text(tagline, 300),
        "description": tidy_text(description, 500),
        "generator": generator,
        "language": language,
        "server": server,
        "signals": signals,
        "text_sample": visible[:3000],
    }


def signals_json(signals: dict) -> str:
    return json.dumps(signals, ensure_ascii=False)
