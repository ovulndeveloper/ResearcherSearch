"""Automatic category detection, tagging and a 0-100 research rank.

Rules are scoped so that footer/navigation noise cannot hijack a category:

* ``url``    - matched against the site URL/path only
* ``strong`` - matched against domain, title, meta description, generator, keywords
* ``body``   - matched against visible page text, always with a low weight
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

FORUM_TECH = {"discourse", "xenforo", "vbulletin", "phpbb", "flarum", "mybb", "invision", "nodebb"}
SHOP_TECH = {"shopify", "woocommerce", "magento", "prestashop", "opencart", "bigcommerce"}
WIKI_TECH = {"mediawiki"}

# host -> category, matched on the exact host or a subdomain of it
KNOWN_HOSTS = {
    "hackthebox.com": "ctf", "hackthebox.eu": "ctf", "tryhackme.com": "ctf",
    "portswigger.net": "ctf", "vulnhub.com": "ctf", "overthewire.org": "ctf",
    "picoctf.org": "ctf", "root-me.org": "ctf", "hackthissite.org": "ctf",
    "ctftime.org": "ctf", "pwn.college": "ctf", "letsdefend.io": "ctf",
    "github.com": "repo", "gitlab.com": "repo", "codeberg.org": "repo",
    "bitbucket.org": "repo", "sourceforge.net": "repo",
    "wikipedia.org": "wiki", "wikimedia.org": "wiki",
    "pastebin.com": "paste", "paste.rs": "paste", "rentry.co": "paste",
    "privatebin.net": "paste", "ghostbin.com": "paste", "dpaste.org": "paste",
    "reddit.com": "social", "twitter.com": "social", "x.com": "social",
    "discord.com": "social", "t.me": "social", "linkedin.com": "social",
    "facebook.com": "social", "mastodon.social": "social",
    "twitch.tv": "social", "youtube.com": "social", "vimeo.com": "social",
    "ebay.com": "marketplace", "aliexpress.com": "marketplace", "etsy.com": "marketplace",
    "vut.cz": "education",
}

RULES: dict[str, list[tuple[str, int, str]]] = {
    "forum": [
        (r"/forums?(/|$|\?)", 6, "url"),
        (r"/(thread|threads|topic|topics|board|boards|discussion)/", 4, "url"),
        (r"\bforum\b", 4, "strong"),
        (r"\bf[oó]rum\b|\bdiskuse\b|\bdiskuze\b|\bforo\b|\bфорум\b|论坛|포럼", 4, "strong"),
        (r"\bmail(ing)? list\b", 5, "strong"),
        (r"\bdiscussion board\b|\bmessage board\b|\bcommunity forum\b", 5, "strong"),
        (r"powered by (discourse|xenforo|vbulletin|phpbb|flarum|mybb|invision)", 8, "strong"),
        (r"\b(register|members|posts|replies|threads|last post|unread|sticky)\b", 1, "body"),
    ],
    "directory": [
        (r"/(directory|links|listing)s?/", 5, "url"),
        (r"\blink directory\b", 7, "strong"),
        (r"\bsubmit (a |your )?(site|link|url|resource)\b", 6, "strong"),
        (r"\bdirectory\b", 5, "strong"),
        (r"\bbrowse\b.*\b(osint|hacking|security) tools?\b|\b(osint|hacking) tools? (directory|list|collection)\b", 3, "strong"),
        (r"\b(intelligence|osint) tools\b|\bosint framework\b|\bmusic index\b|\bindex of\b", 3, "strong"),
        (r"\blist of\b.*\b(sites|forums|tools|resources|blogs)\b", 4, "strong"),
        (r"\bcurated\b|\bcollection of\b|\bhand-?picked\b", 3, "strong"),
        (r"\bkatalog\b|\bodkazy\b|\bseznam odkaz", 4, "strong"),
        (r"目录|导航|网址大全", 4, "strong"),
        (r"\bкаталог\b", 3, "strong"),
        (r"\bbrowse by (category|topic|country)\b", 2, "body"),
    ],
    "shop": [
        (r"/products?/|/shop/|/cart|/checkout|/collections/|/produkt/|/kosik/", 5, "url"),
        (r"\badd to cart\b|\badd-to-cart\b|\bshopping cart\b|\bbuy now\b", 6, "strong"),
        (r"\b(ko[šs][ií]k|objednat|koupit|eshop|e-shop|warenkorb|kaufen|panier|acheter|корзина|купить)\b", 4, "strong"),
        (r"购物车|商城|立即购买|加入购物车", 5, "strong"),
        (r"\bshop\b.*\b(tools|gear|hardware|merch|swag|clothes)\b", 4, "strong"),
        (r"\bswag\b|\bmerch(andise)?\b|\bapparel\b", 4, "strong"),
        (r"\bfree shipping\b|\bshipping\b.*\borders?\b", 3, "strong"),
        (r"\bcena\b|\bceny\b|\bsleva\b|\bslevy\b|\bdoprava\b|\bgutschein\b|\brabatt\b|\bdeals?\b", 3, "strong"),
        (r"\bv[ýy]prodej\b|\bakce\b|\bdiscount\b", 3, "strong"),
        (r"\bjewelry\b|\bnecklace\b|\bpendant\b|\brings?\b", 3, "strong"),
        (r"[$€£]\s?\d+|\b\d+[,.]\d+\s?(kč|eur|€|\$|£)", 2, "body"),
        (r"\badd to cart\b|\bcheckout\b", 2, "body"),
    ],
    "marketplace": [
        (r"\bmarketplace\b", 6, "strong"),
        (r"\bbuyers?\b|\bsellers?\b|\bclassifieds?\b", 3, "strong"),
        (r"\bescrow\b|\bmulti-?vendor\b", 3, "strong"),
        (r"\bbazar\b|\binzerce\b|\baukce\b|\bauction\b", 4, "strong"),
    ],
    "ctf": [
        (r"\bcapture the flag\b|\bctf\b", 8, "strong"),
        (r"\bchallenges?\b.*\b(flag|score|points|leaderboard)\b", 4, "strong"),
        (r"\bwrite-?ups?\b|\bwalkthroughs?\b", 3, "strong"),
        (r"\bhack ?the ?box\b|\btryhackme\b|\bport ?swigger\b|\boverthewire\b|\bvulnhub\b|\bpicoctf\b", 8, "strong"),
        (r"\bhands-?on labs?\b|\bcyber range\b|\bhacking labs?\b", 4, "strong"),
        (r"\b(flag|scoreboard|points|challenge)\b", 1, "body"),
    ],
    "docs": [
        (r"/docs?/|/documentation/|/manual/|/reference/", 5, "url"),
        (r"\bdocumentation\b|\bhandbook\b|\bmanual\b|\bapi reference\b", 4, "strong"),
        (r"\bgetting started\b|\btutorials?\b", 2, "strong"),
        (r"\bwhat is\b|\bdefinition\b|\bexplained\b|\bguide to\b", 3, "strong"),
    ],
    "wiki": [
        (r"/wiki/|/w/", 6, "url"),
        (r"\bwiki\b", 5, "strong"),
        (r"mediawiki", 6, "strong"),
        (r"\bedit this page\b|\bpage history\b|\bfrom wikipedia\b", 2, "body"),
    ],
    "paste": [
        (r"pastebin|paste\.rs|hastebin|ghostbin|dpaste|rentry|privatebin", 8, "strong"),
        (r"\bpaste\b|\bsnippet\b|\braw text\b", 3, "strong"),
        (r"\bburn after read\b", 3, "strong"),
    ],
    "news": [
        (r"/news/|/article/|/stories/|/press/", 4, "url"),
        (r"\bnews\b.*\b(security|cyber|hacking|technology)\b", 4, "strong"),
        (r"\bbreaking news\b|\blatest news\b|\bnewsletter\b", 4, "strong"),
        (r"\bnovinky\b|\bzpravy\b|\bzprávy\b|\baktuality\b", 4, "strong"),
        (r"\bnachrichten\b|\bactualit[eé]s\b|\bnoticias\b", 3, "strong"),
        (r"新闻|资讯", 4, "strong"),
        (r"\bmagazine\b|\bpress release\b|\bjournal\b", 2, "strong"),
        (r"\binformuje\b|\bmagaz[íi]n\b", 3, "strong"),
    ],
    "vendor": [
        (r"\bcyber ?security (vendor|company|platform|solutions?|products?|services?)\b", 5, "strong"),
        (r"\bsecurity (vendor|company|platform|solution|product)\b", 4, "strong"),
        (r"\binformation security\b|\benterprise (information )?security\b", 3, "strong"),
        (r"\bcyber ?security (für|for) (unternehmen|business|enterprise)", 4, "strong"),
        (r"\bsecurity (audit|consulting|assessment)s?\b", 3, "strong"),
        (r"\bpro firmy\b|\bpro organizace\b", 2, "strong"),
        (r"\bkybernetick[aá] bezpečnost\b|\bkyberbezpečnost\b", 3, "strong"),
        (r"\bpomáháme\b.*\b(firmám|institucím|společnostem)\b", 3, "strong"),
        (r"\bthreat (protection|detection|intelligence)\b", 4, "strong"),
        (r"\bendpoint (security|protection)\b|\bnext-?gen(eration)? firewall\b", 4, "strong"),
        (r"\bmanaged (security|detection|soc)\b|\bsecurity operations\b", 4, "strong"),
        (r"\bpenetration testing\b|\bpentest\b|\bred team(ing)?\b|\bsecurity audit\b", 4, "strong"),
        (r"\brequest a demo\b|\bpricing\b", 2, "strong"),
    ],
    "company": [
        (r"/about/|/company/|/careers/", 3, "url"),
        (r"\babout us\b|\bour team\b|\bcareers\b", 2, "strong"),
        (r"\b(solutions?|services?|consult(ing|ancy)|agency|institute)\b", 2, "strong"),
        (r"\bheadquarters\b|\boffices?\b", 1, "strong"),
    ],
    "repo": [
        (r"\brepository\b|\bsource code\b", 3, "strong"),
        (r"/blob/|/tree/|/releases/", 4, "url"),
    ],
    "tool": [
        (r"/tools?/|/app/|/playground/", 4, "url"),
        (r"\bonline tool\b|\bgenerator\b|\bconverter\b|\bcalculator\b|\bchecker\b|\bscanner\b", 4, "strong"),
        (r"\b(osint|intelligence|investigation|security) tool\b", 3, "strong"),
        (r"\bdistribution\b|\boperating system\b|\blinux distro\b", 3, "strong"),
    ],
    "education": [
        (r"\buniversity\b|\bcollege\b|\bcertification\b|\btraining\b|\bcourses?\b|\bacademy\b|\bschool\b", 4, "strong"),
        (r"\bcurriculum\b|\bstudents?\b|\bcampus\b|\bfernstudium\b|\bweiterbildung\b", 4, "strong"),
        (r"\binstitute\b", 3, "strong"),
        (r"\buniverzita\b|\bškola\b|\bskola\b|\bgymn[aá]zium\b", 4, "strong"),
        (r"大学|学院", 4, "strong"),
    ],
    "government": [
        (r"\bgovernment\b|\bministry\b|\bcert-?in\b|\bnist\b|\bstandards? bod(y|ies)\b", 3, "strong"),
        (r"\bministerstvo\b|\bvl[aá]da\b|\b[uú][řr]ad\b", 4, "strong"),
        (r"政府|政务", 4, "strong"),
    ],
    "social": [
        (r"\bfollowers\b|\bsocial network\b", 3, "strong"),
    ],
    "blog": [
        (r"/blog/|/posts?/\d{4}/|/archives?/", 5, "url"),
        (r"\bblog\b", 4, "strong"),
        (r"\bposted on\b|\bwritten by\b", 2, "strong"),
    ],
    "personal": [
        (r"/~[a-z0-9]+/", 4, "url"),
        (r"\babout me\b|\bmy (portfolio|resume|cv|website)\b", 3, "strong"),
    ],
}

# Country/label hints used when the page text gives no clue.
TLD_HINTS = {
    "government": {"gov", "mil", "gob", "gouv", "govt", "europa"},
    "education": {"edu"},
}

# Subdomain / hostname words that strongly suggest a site type (store.example.com).
HOST_HINTS = {
    "forum": "forum", "forums": "forum", "board": "forum", "boards": "forum",
    "shop": "shop", "store": "shop", "directory": "directory", "wiki": "wiki",
    "news": "news", "blog": "blog", "ctf": "ctf", "paste": "paste",
    "market": "marketplace", "marketplace": "marketplace",
}

# Higher = more valuable for this research use-case.
CATEGORY_INTEREST = {
    "forum": 14, "directory": 14, "shop": 11, "marketplace": 11, "ctf": 16,
    "paste": 12, "docs": 10, "wiki": 8, "news": 7, "vendor": 9, "tool": 9,
    "education": 8, "government": 8, "repo": 6, "company": 6, "social": 4,
    "blog": -8, "personal": -5, "unclassified": 0,
}

CYBER_STRONG = {
    "hacking", "hacker", "pentest", "penetration testing", "ctf", "malware",
    "ransomware", "exploit", "vulnerability", "bug bounty", "osint",
    "red team", "blue team", "infosec", "cybersecurity", "cyber security",
    "threat intelligence", "reverse engineering", "forensics", "darkweb",
    "dark web", "siem", "soc", "ddos", "botnet", "0day", "zero-day",
    "wireless", "lockpicking", "opsec",
}


def _host_matches(host: str, known: str) -> bool:
    return host == known or host.endswith("." + known)


def classify(site: dict, extracted: dict) -> dict:
    signals = extracted.get("signals", {}) or {}
    url = (extracted.get("url") or site.get("url") or "").lower()
    domain = (site.get("domain") or "").lower()
    host = domain.lstrip("www.") if domain.startswith("www.") else domain

    strong_hay = " ".join([
        domain, url,
        extracted.get("title", ""),
        extracted.get("tagline", ""),
        extracted.get("description", ""),
        extracted.get("generator", ""),
        signals.get("meta_keywords", ""),
        " ".join(signals.get("tech", [])),
    ]).lower()
    body_hay = (extracted.get("text_sample") or "").lower()
    path = urlsplit(url).path or "/"
    has_content = bool(extracted.get("title") or extracted.get("tagline") or body_hay)

    scores: dict[str, float] = {}
    strong_counts: dict[str, int] = {}
    matched: dict[str, list[str]] = {}

    for category, rules in RULES.items():
        score = 0.0
        strong_hits = 0
        hits: list[str] = []
        for pattern, weight, scope in rules:
            if scope == "url":
                # A path alone is weak evidence on empty/blocked pages, and the
                # further the match sits in the path, the less it means.
                if not has_content:
                    continue
                match = re.search(pattern, path, re.I)
                if not match:
                    continue
                depth = max(0, path[: match.start()].count("/") - 1)
                factor = 1.0 if depth == 0 else 0.7 if depth == 1 else 0.5 if depth == 2 else 0.3
                score += weight * factor
                hits.append(f"url:{pattern}")
                strong_hits += 1
                continue
            hay = body_hay if scope == "body" else strong_hay
            if re.search(pattern, hay, re.I):
                score += weight
                hits.append(f"{scope}:{pattern}")
                if scope != "body":
                    strong_hits += 1
        if score:
            scores[category] = score
            strong_counts[category] = strong_hits
            matched[category] = hits

    # Host based hard signals.
    for known, category in KNOWN_HOSTS.items():
        if _host_matches(host, known):
            scores[category] = scores.get(category, 0) + 12
            strong_counts[category] = strong_counts.get(category, 0) + 1
            matched.setdefault(category, []).append(f"host:{known}")
            break

    # TLD hints: .gov/.mil are government, .edu and .ac.xx are academic.
    labels = host.split(".")
    hinted = ""
    if set(labels) & TLD_HINTS["government"]:
        hinted = "government"
    elif (set(labels) & TLD_HINTS["education"]) or (len(labels) >= 2 and labels[-2] == "ac"):
        hinted = "education"
    if hinted:
        scores[hinted] = scores.get(hinted, 0) + 4
        strong_counts[hinted] = strong_counts.get(hinted, 0) + 1
        matched.setdefault(hinted, []).append(f"tld:{hinted}")

    # Host/subdomain hints: shop.example.com, forum.example.org, store.example.net.
    for label in labels:
        kind = HOST_HINTS.get(label)
        if kind:
            scores[kind] = scores.get(kind, 0) + 5
            strong_counts[kind] = strong_counts.get(kind, 0) + 1
            matched.setdefault(kind, []).append(f"host:{label}")
            break

    # TLS / generator fingerprints.
    tech = set(signals.get("tech", []))
    if tech & FORUM_TECH:
        scores["forum"] = scores.get("forum", 0) + 12
        strong_counts["forum"] = strong_counts.get("forum", 0) + 1
        matched.setdefault("forum", []).append("tech:forum-software")
    if tech & SHOP_TECH:
        scores["shop"] = scores.get("shop", 0) + 12
        strong_counts["shop"] = strong_counts.get("shop", 0) + 1
        matched.setdefault("shop", []).append("tech:shop-platform")
    if tech & WIKI_TECH:
        scores["wiki"] = scores.get("wiki", 0) + 10
        strong_counts["wiki"] = strong_counts.get("wiki", 0) + 1
        matched.setdefault("wiki", []).append("tech:mediawiki")
    if signals.get("has_cart"):
        scores["shop"] = scores.get("shop", 0) + 3
    if signals.get("has_thread") and signals.get("has_login"):
        scores["forum"] = scores.get("forum", 0) + 2
    if signals.get("links", 0) > 120 and signals.get("words", 0) < 350:
        scores["directory"] = scores.get("directory", 0) + 2
    if signals.get("has_cart") and any(k in host for k in ("store", "shop", "merch")):
        scores["shop"] = scores.get("shop", 0) + 8
        strong_counts["shop"] = strong_counts.get("shop", 0) + 1
        matched.setdefault("shop", []).append("host:store-subdomain")
    # Only categories with real (non-body) evidence can win.
    candidates = {
        cat: score for cat, score in scores.items()
        if strong_counts.get(cat, 0) >= 1 and score >= 3
    }

    if not candidates:
        category, confidence = "unclassified", 0.0
    else:
        adjusted = {
            cat: score * (1 + max(0, CATEGORY_INTEREST.get(cat, 0)) / 50)
            for cat, score in candidates.items()
        }
        category = max(adjusted, key=adjusted.get)
        total = sum(adjusted.values()) or 1
        confidence = round(min(0.99, adjusted[category] / total), 2)

    tags = {category} if category != "unclassified" else set()
    for term in CYBER_STRONG:
        if term in strong_hay or term in body_hay:
            tags.add(term)
    for t in signals.get("tech", [])[:5]:
        tags.add(t)
    tags = sorted(t for t in tags if t)

    # Subcategory: the most structural piece of evidence, e.g. discourse, /forum/.
    subcategory = ""
    hits = matched.get(category, [])
    for hit in hits:
        if hit.startswith("tech:"):
            subcategory = hit.split(":", 1)[1]
            break
    if not subcategory:
        for hit in hits:
            if hit.startswith("url:"):
                paths = re.findall(r"/[a-z0-9-]{2,}", hit.split(":", 1)[1])
                if paths:
                    subcategory = paths[0].strip("/")[:40]
                break
    if not subcategory and hits:
        subcategory = re.sub(r"[^\w\s/-]", "", hits[0].split(":", 1)[1])[:40]

    rank = _rank(extracted, signals, category, confidence)

    return {
        "category": category,
        "subcategory": subcategory,
        "category_confidence": confidence,
        "tags": ", ".join(tags[:12]),
        "rank": rank,
        "matched": {k: v[:5] for k, v in matched.items() if v},
    }


def _rank(extracted: dict, signals: dict, category: str, confidence: float) -> int:
    score = 20.0
    if str(extracted.get("url", "")).startswith("https"):
        score += 5
    tagline = extracted.get("tagline", "") or ""
    if len(tagline) >= 40:
        score += 8
    elif len(tagline) >= 15:
        score += 4
    if extracted.get("title"):
        score += 3

    score += min(16, signals.get("cyber_hits", 0) * 2)
    score += min(8, confidence * 8)
    score += max(-12, min(16, CATEGORY_INTEREST.get(category, 0)))

    words = signals.get("words", 0)
    if words > 400:
        score += 3
    elif words < 40:
        score -= 6
    if signals.get("has_cart") or signals.get("has_thread"):
        score += 3
    if extracted.get("language") in ("", "en"):
        score += 2
    if category in ("blog", "personal"):
        score -= 6
    if not extracted.get("tagline") and not extracted.get("title"):
        score -= 12

    return int(max(0, min(100, round(score))))
