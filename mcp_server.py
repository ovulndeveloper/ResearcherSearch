#!/usr/bin/env python3
"""MCP (Model Context Protocol) server over stdio for the Researcher bot.

Lets AI agents such as OpenCode, Codex or Claude use the bot's search:

- ``search_web``      run a query on one of the 21 search sources
- ``discover_sites``  search engines for a topic and save new domains to the DB
- ``list_sites``      query the local SQLite database
- ``site_stats``      dashboard totals

The server speaks newline-delimited JSON-RPC 2.0 on stdin/stdout (the MCP
stdio transport). Nothing else may be written to stdout, so every log line
goes to stderr.

Run it from an MCP client, not by hand:

    python mcp_server.py
"""

from __future__ import annotations

import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from researcher.db import Database  # noqa: E402
from researcher.discover import (ENGINE_LABELS, SEARCHERS, dork_search, expand_keywords,
                                 search_with_failover)  # noqa: E402
from researcher.pipeline import collect_candidates  # noqa: E402
from researcher.util import parse_host  # noqa: E402

SERVER_NAME = "researcher"
SERVER_VERSION = "1.0.0"
DB_PATH = os.environ.get("RESEARCHER_DB", os.path.join(BASE_DIR, "data", "researcher.db"))

_DB: Database | None = None


def _db() -> Database:
    global _DB
    if _DB is None:
        _DB = Database(DB_PATH)
    return _DB


# --------------------------------------------------------------------- tools
ENGINE_KEYS = list(SEARCHERS)

TOOLS = [
    {
        "name": "search_web",
        "description": (
            "Search the web with one of the Researcher bot's search sources and return "
            "result URLs. Good for live reconnaissance. Engines include classic search "
            "engines plus special sources: urlscan and crt (certificates) take a "
            "domain/TLD, commoncrawl and wayback take a domain/TLD, ahmia searches "
            "Tor onion sites."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query, e.g. 'cyber security forum' or '.ir'"},
                "engine": {"type": "string", "enum": ENGINE_KEYS, "default": "ddg",
                           "description": "Search source to use."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 60, "default": 10},
                "pages": {"type": "integer", "minimum": 1, "maximum": 10, "default": 1,
                          "description": "Deep search: paginate this many result pages."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "discover_sites",
        "description": (
            "Run search queries on several engines at once, keep the new domains and "
            "save them into the Researcher database (they appear in the panel). "
            "Returns the newly saved domains."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "queries": {"type": "string",
                            "description": "One query per line or comma separated."},
                "engines": {"type": "array", "items": {"type": "string", "enum": ENGINE_KEYS},
                            "default": ["ddg"]},
                "per_query": {"type": "integer", "minimum": 5, "maximum": 60, "default": 10},
                "skip_list_pages": {"type": "boolean", "default": True,
                                    "description": "Drop blog/archive/category listing pages."},
            },
            "required": ["queries"],
        },
    },
    {
        "name": "dork_search",
        "description": (
            "Run a dork query (inurl:, intitle:, intext:, filetype:, site:) on several "
            "engines at once and return full result URLs. Use it to find exposed "
            "endpoints or misconfigurations, e.g. 'inurl:php?id=' or 'intitle:\"index of\"'. "
            "Nothing is saved to the database."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Dork query, e.g. inurl:php?id="},
                "engines": {"type": "array", "items": {"type": "string", "enum": ENGINE_KEYS},
                            "default": ["ddg", "bing", "google"]},
                "limit": {"type": "integer", "minimum": 5, "maximum": 100, "default": 20},
                "pages": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1,
                          "description": "Deep dork search: paginate this many result pages per engine."},
                "target": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0,
                           "description": "How many URLs you need in total (0 = everything found)."},
                "region": {"type": "string", "default": "wt-wt",
                           "description": "Result region, e.g. wt-wt (worldwide), us-en, de-de, ir-ir."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "save_dork_sites",
        "description": "Save URLs found by dork searches into the Dork sites collection of the Researcher database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}},
                "dork": {"type": "string", "description": "The dork query that found them."},
            },
            "required": ["urls"],
        },
    },
    {
        "name": "list_dork_sites",
        "description": "List saved dork sites (URLs found with dorks), newest first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Free text over URL, host, dork."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
    },
    {
        "name": "list_sites",
        "description": "Query the sites stored in the local Researcher database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Free text over domain, title, tagline, tags, notes."},
                "category": {"type": "string"},
                "status": {"type": "string"},
                "min_rank": {"type": "integer", "minimum": 0, "maximum": 100},
                "sort": {"type": "string", "enum": ["rank", "rank_asc", "new", "checked", "domain"],
                         "default": "rank"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
    },
    {
        "name": "site_stats",
        "description": "Totals of the Researcher database: sites, fetched, failed, average rank, categories, languages, sources.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class ToolError(Exception):
    """Error reported to the AI client as a failed tool result (not a crash)."""


def _require_ai() -> None:
    """Write tools are blocked when AI features are disabled in the panel settings."""
    if _db().get_setting("AI_ENABLED", "1") == "0":
        raise ToolError("AI features are disabled in the panel settings (Settings tab).")


def tool_search_web(args: dict) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolError("query is required")
    engine = str(args.get("engine") or "ddg")
    if engine not in SEARCHERS:
        raise ToolError(f"unknown engine '{engine}'. Use one of: {', '.join(ENGINE_KEYS)}")
    limit = max(1, min(60, int(args.get("limit") or 10)))
    pages = max(1, min(10, int(args.get("pages") or 1)))
    urls, err, used = search_with_failover(engine, query, limit, pages=pages)
    if not urls:
        raise ToolError(f"no results for '{query}' on {engine}: {err or 'empty response'}")
    note = ""
    if used.startswith("fallback:"):
        note = f" (engine blocked, results from {used.split(':', 1)[1]})"
    elif used:
        note = " (via proxy)"
    label = ENGINE_LABELS.get(engine, engine)
    return (f"{len(urls)} result(s) for '{query}' on {label}{note}:\n"
            + "\n".join(f"{i}. {u}" for i, u in enumerate(urls, 1)))


def tool_discover_sites(args: dict) -> str:
    _require_ai()
    queries = expand_keywords(str(args.get("queries") or ""), False)
    if not queries:
        raise ToolError("queries is required")
    engines = [e for e in (args.get("engines") or ["ddg"]) if e in SEARCHERS] or ["ddg"]
    per_query = max(5, min(60, int(args.get("per_query") or 10)))
    skip = bool(args.get("skip_list_pages", True))
    log_lines: list[str] = []

    def log(line: str) -> None:
        log_lines.append(line)
        print(line, file=sys.stderr)

    rows = collect_candidates(_db(), queries, engines, per_query, log,
                              pages=1, skip_list_pages=skip)
    if not rows:
        tail = "\n".join(log_lines[-6:])
        return "No new domains saved (already stored, or the engines returned nothing)." + (f"\n{tail}" if tail else "")
    lines = [f"{r['domain']}" for r in rows[:200]]
    more = "\n... (truncated)" if len(rows) > 200 else ""
    return f"{len(rows)} new domain(s) saved to the database:\n" + "\n".join(lines) + more


def tool_dork_search(args: dict) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolError("query is required")
    engines = [e for e in (args.get("engines") or ["ddg", "bing", "google"]) if e in SEARCHERS]
    if not engines:
        raise ToolError("no valid engine selected")
    limit = max(5, min(60, int(args.get("limit") or 20)))
    pages = max(1, min(50, int(args.get("pages") or 1)))
    target = max(0, min(10000, int(args.get("target") or 0)))
    region = str(args.get("region") or "wt-wt")[:12]
    urls, errors = dork_search(query, engines, limit, region=region, pages=pages)
    collected = len(urls)
    if target:
        urls = urls[:target]
    if not urls:
        detail = "; ".join(f"{e['engine']}: {e['error']}" for e in errors[:4])
        raise ToolError(f"no results for '{query}'" + (f" ({detail})" if detail else ""))
    note = ""
    if target:
        note += f"\nrequested {target}, collected {collected}"
    if errors:
        note += "\nblocked/failed: " + "; ".join(f"{e['engine']}: {e['error']}" for e in errors[:4])
    return f"{len(urls)} URL(s) for '{query}':\n" + "\n".join(urls) + note


def tool_save_dork_sites(args: dict) -> str:
    _require_ai()
    urls = args.get("urls") or []
    if isinstance(urls, str):
        urls = urls.splitlines()
    dork = str(args.get("dork") or "")[:200]
    added = 0
    for url in urls[:500]:
        url = str(url).strip()
        if not url.startswith(("http://", "https://")):
            continue
        host = parse_host(url)
        if not host:
            continue
        if _db().add_dork_site(url.split("#", 1)[0], host, dork, ""):
            added += 1
    return f"{added} URL(s) saved to Dork sites."


def tool_list_dork_sites(args: dict) -> str:
    rows, total = _db().list_dork_sites(
        q=str(args.get("q") or "").strip(),
        limit=max(1, min(100, int(args.get("limit") or 20))),
    )
    if not rows:
        return "No dork sites saved."
    lines = [f"{total} saved (showing {len(rows)}):"]
    for r in rows:
        lines.append(f"{r['url']} | dork: {r['dork'] or '-'} | host: {r['host']}")
    return "\n".join(lines)


def tool_list_sites(args: dict) -> str:
    rows, total = _db().list_sites(
        q=str(args.get("q") or "").strip(),
        category=str(args.get("category") or "all"),
        status=str(args.get("status") or "all"),
        min_rank=max(0, min(100, int(args.get("min_rank") or 0))),
        sort=str(args.get("sort") or "rank"),
        limit=max(1, min(100, int(args.get("limit") or 20))),
    )
    if not rows:
        return "No sites match."
    out = [f"{total} site(s) match (showing {len(rows)}):",
           "domain | category | rank | status | tagline"]
    for r in rows:
        tagline = (r.get("tagline") or r.get("title") or "").replace("\n", " ")[:90]
        out.append(f"{r['domain']} | {r['category']} | {r['rank']} | {r['status']} | {tagline}")
    return "\n".join(out)


def tool_site_stats(_args: dict) -> str:
    data = _db().stats()
    lines = [
        f"total: {data['total']} | fetched: {data['ready']} | failed: {data['failed']} | avg rank: {data['avg_rank']}",
        "categories: " + (", ".join(f"{c['category']} {c['n']}" for c in data["categories"][:12]) or "-"),
        "languages:  " + (", ".join(f"{l['language']} {l['n']}" for l in data["languages"][:12]) or "-"),
        "sources:    " + (", ".join(f"{s['source']} {s['n']}" for s in data["sources"][:12]) or "-"),
    ]
    return "\n".join(lines)


TOOL_HANDLERS = {
    "search_web": tool_search_web,
    "discover_sites": tool_discover_sites,
    "dork_search": tool_dork_search,
    "save_dork_sites": tool_save_dork_sites,
    "list_dork_sites": tool_list_dork_sites,
    "list_sites": tool_list_sites,
    "site_stats": tool_site_stats,
}


# ------------------------------------------------------------------ protocol
def _send(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(msg_id, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _error(msg_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _call_tool(params: dict) -> dict:
    name = str(params.get("name") or "")
    args = params.get("arguments") or {}
    handler = TOOL_HANDLERS.get(name)
    if not handler:
        return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
    # Anything a library prints to stdout would corrupt the protocol: divert it.
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        text = handler(args if isinstance(args, dict) else {})
        return {"content": [{"type": "text", "text": text}]}
    except ToolError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    except Exception as exc:  # keep the server alive on tool bugs
        return {"content": [{"type": "text", "text": f"{name} failed: {str(exc)[:300]}"}], "isError": True}
    finally:
        sys.stdout = real_stdout


def _protocol_version(msg: dict) -> str:
    requested = (msg.get("params") or {}).get("protocolVersion")
    return requested if isinstance(requested, str) and requested else "2025-06-18"


INSTRUCTIONS = (
    "Researcher is a local website research bot for cybersecurity work. Use search_web "
    "to search with its engines, discover_sites to save new domains into its database, "
    "and list_sites / site_stats to inspect what was found."
)


def serve() -> None:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _error(None, -32700, "Parse error")
            continue
        if not isinstance(msg, dict) or not msg.get("method"):
            continue  # responses to our own messages: ignore
        method = msg["method"]
        msg_id = msg.get("id")
        if method.startswith("notifications/"):
            continue
        try:
            if method == "initialize":
                _result(msg_id, {
                    "protocolVersion": _protocol_version(msg),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": INSTRUCTIONS,
                })
            elif method == "ping":
                _result(msg_id, {})
            elif method == "tools/list":
                _result(msg_id, {"tools": TOOLS})
            elif method == "tools/call":
                _result(msg_id, _call_tool(msg.get("params") or {}))
            elif method == "resources/list":
                _result(msg_id, {"resources": []})
            elif method == "prompts/list":
                _result(msg_id, {"prompts": []})
            else:
                _error(msg_id, -32601, f"Method not found: {method}")
        except Exception as exc:  # safety net, never kill the session
            _error(msg_id, -32603, f"Internal error: {str(exc)[:200]}")


if __name__ == "__main__":
    serve()
