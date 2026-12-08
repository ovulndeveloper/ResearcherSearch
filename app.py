"""Flask panel + JSON API for the researcher bot."""

from __future__ import annotations

import csv
import io
import json
import os
import sys

from flask import Flask, Response, jsonify, render_template, request

from researcher.db import Database
from researcher.discover import ENGINE_LABELS, dork_search
from researcher.pipeline import JobManager
from researcher.proxies import get_pool
from researcher.util import now_iso, parse_host, split_domain

FROZEN = bool(getattr(sys, "frozen", False))
# Code and assets: the source folder, or the PyInstaller bundle when frozen.
RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
# Data: next to the executable so the database survives restarts when frozen.
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("RESEARCHER_DB", os.path.join(BASE_DIR, "data", "researcher.db"))

app = Flask(
    __name__,
    static_folder=os.path.join(RESOURCE_DIR, "static"),
    template_folder=os.path.join(RESOURCE_DIR, "templates"),
)
app.config["JSON_SORT_KEYS"] = False
db = Database(DB_PATH)
jobs = JobManager(db)

# Panel settings persisted in SQLite. Keys are env var names so the whole bot
# (panel, pipeline, MCP server) can share them. ("kind", default, min, max)
SETTINGS_SPEC = {
    "AI_ENABLED": ("flag", "1"),
    "RESEARCHER_SEARCH_WORKERS": ("int", "8", 1, 32),
    "RESEARCHER_FETCH_WORKERS": ("int", "12", 1, 64),
    "RESEARCHER_PROXY_ONLY": ("flag", "0"),
    "RESEARCHER_PROXY_ATTEMPTS": ("int", "3", 1, 10),
    "RESEARCHER_ENGINE_FALLBACK": ("flag", "1"),
    "RESEARCHER_FETCH_PROXY_FALLBACK": ("flag", "1"),
    "RESPECT_ROBOTS": ("flag", "1"),
    "RESEARCHER_SKIP_LIST_PAGES": ("flag", "1"),
    "RESEARCHER_DEFAULT_ENGINES": ("text", "ddg,bing,yandex,baidu,seznam"),
    "RESEARCHER_DEFAULT_PER_QUERY": ("int", "15", 5, 60),
    "RESEARCHER_DEFAULT_MAX_SITES": ("int", "300", 1, 200000),
    "RESEARCHER_DEFAULT_PAGES": ("int", "10", 1, 60),
    "RESEARCHER_DEFAULT_REGION": ("text", "wt-wt"),
}


def _apply_saved_settings() -> None:
    """Copy saved settings into the environment (explicit env vars win)."""
    for key, value in db.all_settings().items():
        if key in SETTINGS_SPEC:
            os.environ.setdefault(key, value)


_apply_saved_settings()



def _int(value, default: int = 0, lo: int | None = None, hi: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None:
        number = max(lo, number)
    if hi is not None:
        number = min(hi, number)
    return number


def _flag(value) -> int | None:
    """Optional 0/1 filter: absent or 'all' means no filter."""
    if value is None or value in ("", "all"):
        return None
    return _int(value, 0, 0, 1)


# --------------------------------------------------------------------- pages
@app.get("/")
def index():
    return render_template("index.html", engines=ENGINE_LABELS)


# ----------------------------------------------------------------------- api
@app.get("/api/health")
def health():
    return jsonify({"ok": True, "db": DB_PATH, "time": now_iso()})


@app.get("/api/settings")
def get_settings():
    stored = db.all_settings()
    settings = {}
    for key, spec in SETTINGS_SPEC.items():
        settings[key] = stored.get(key, os.environ.get(key, spec[1]))
    size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
    return jsonify({
        "settings": settings,
        "db_path": DB_PATH,
        "db_size": size,
        "counts": db.data_counts(),
    })


@app.post("/api/settings")
def save_settings():
    body = request.get_json(silent=True) or {}
    saved = {}
    for key, raw in body.items():
        spec = SETTINGS_SPEC.get(key)
        if not spec:
            continue
        kind = spec[0]
        value = str(raw)
        if kind == "flag":
            value = "1" if value.strip().lower() in ("1", "true", "on", "yes") else "0"
        elif kind == "int":
            value = str(_int(value, int(spec[1]), spec[2], spec[3]))
        else:
            value = value.strip()[:300]
        db.set_setting(key, value)
        os.environ[key] = value
        saved[key] = value
    return jsonify({"saved": saved})


@app.get("/api/settings/backup")
def backup_database():
    """Consistent copy of the SQLite database (WAL included) as a download."""
    import sqlite3
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(path)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        with open(path, "rb") as handle:
            data = handle.read()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return Response(
        data,
        mimetype="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=researcher-backup.db"},
    )


@app.get("/api/stats")
def stats():
    data = db.stats()
    data["recent_jobs"] = db.recent_jobs(8)
    return jsonify(data)


@app.get("/api/sites")
def list_sites():
    args = request.args
    rows, total = db.list_sites(
        q=args.get("q", "").strip(),
        category=args.get("category", "all"),
        language=args.get("language", "all"),
        status=args.get("status", "all"),
        min_rank=_int(args.get("min_rank"), 0, 0, 100),
        bookmarked=_flag(args.get("bookmarked")),
        viewed=_flag(args.get("viewed")),
        sort=args.get("sort", "rank"),
        limit=_int(args.get("limit"), 50, 1, 500),
        offset=_int(args.get("offset"), 0, 0),
    )
    for row in rows:
        try:
            row["signals"] = json.loads(row.get("signals") or "{}")
        except ValueError:
            row["signals"] = {}
    return jsonify({"total": total, "rows": rows})


@app.get("/api/sites/<int:site_id>")
def get_site(site_id):
    row = db.get_site(site_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    try:
        row["signals"] = json.loads(row.get("signals") or "{}")
    except ValueError:
        row["signals"] = {}
    return jsonify(row)


@app.patch("/api/sites/<int:site_id>")
def patch_site(site_id):
    row = db.get_site(site_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    fields = {}
    if "notes" in body:
        fields["notes"] = str(body["notes"])[:4000]
    if body.get("category"):
        cat = str(body["category"]).strip().lower()[:40]
        if cat:
            db.ensure_category(cat, "Added from panel", 5)
            fields["category"] = cat
    if "rank" in body:
        fields["rank"] = _int(body["rank"], 0, 0, 100)
    if "tags" in body:
        fields["tags"] = str(body["tags"])[:400]
    if "bookmarked" in body:
        fields["bookmarked"] = 1 if body["bookmarked"] else 0
    if "viewed" in body:
        fields["viewed"] = 1 if body["viewed"] else 0
        if body["viewed"]:
            fields["viewed_at"] = now_iso()
    if not fields:
        return jsonify({"error": "nothing to update"}), 400
    db.update_site(row["domain"], **fields)
    return jsonify(db.get_site(site_id))


@app.post("/api/sites/<int:site_id>/bookmark")
def bookmark_site(site_id):
    row = db.get_site(site_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    db.update_site(row["domain"], bookmarked=1 if body.get("bookmarked", True) else 0)
    return jsonify(db.get_site(site_id))


@app.post("/api/sites/<int:site_id>/viewed")
def viewed_site(site_id):
    row = db.get_site(site_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    db.update_site(row["domain"], viewed=1, viewed_at=now_iso())
    return jsonify(db.get_site(site_id))


@app.delete("/api/sites/<int:site_id>")
def delete_site(site_id):
    if not db.get_site(site_id):
        return jsonify({"error": "not found"}), 404
    db.delete_site(site_id)
    return jsonify({"deleted": site_id})


@app.post("/api/sites/clear")
def clear_sites():
    """Delete all sites. Bookmarks are kept unless keep_bookmarks is false."""
    body = request.get_json(silent=True) or {}
    keep = body.get("keep_bookmarks", True)
    keep = True if keep is None else bool(keep)
    deleted = db.delete_all_sites(keep_bookmarked=keep)
    return jsonify({"deleted": deleted, "kept_bookmarks": keep})


@app.post("/api/sites")
def add_sites():
    """Manually add domains or URLs (one per line)."""
    body = request.get_json(silent=True) or {}
    text = str(body.get("text", ""))
    should_scan = bool(body.get("scan", True))
    mark_bookmark = bool(body.get("bookmark", False))
    added = 0
    bookmarked = 0
    ids = []
    for line in text.replace(",", "\n").splitlines():
        line = line.strip()
        if not line:
            continue
        host = parse_host(line)
        if not host:
            continue
        root, _ = split_domain(host)
        url = line if line.startswith(("http://", "https://")) else f"https://{host}"
        is_new = db.add_site(host, root, url, "manual", "")
        row = db.get_site_by_domain(host)
        if not row:
            continue
        if mark_bookmark and not row["bookmarked"]:
            db.update_site(host, bookmarked=1)
            bookmarked += 1
        if is_new:
            added += 1
        # Also refresh sites that already existed when the user asked to scan.
        if should_scan and row["id"] not in ids:
            ids.append(row["id"])
    job_id = None
    if should_scan and ids:
        job_id = jobs.start_rescan(ids[:200])
    return jsonify({"added": added, "bookmarked": bookmarked, "job_id": job_id})


@app.post("/api/discover")
def discover():
    body = request.get_json(silent=True) or {}
    queries = str(body.get("queries", "")).strip()
    if not queries:
        return jsonify({"error": "queries required"}), 400
    engines = body.get("engines") or ["ddg"]
    engines = [e for e in engines if e in ENGINE_LABELS]
    params = {
        "queries": queries,
        "engines": engines,
        "per_query": _int(body.get("per_query"), 15, 5, 60),
        "fetch": bool(body.get("fetch", True)),
        "expand": bool(body.get("expand", False)),
        "max_sites": _int(body.get("max_sites"), 400, 1, 200000),
        "region": str(body.get("region", "wt-wt") or "wt-wt"),
        "pages": _int(body.get("pages"), 1, 1, 60),
        "domain_filter": str(body.get("domain_filter", "") or "")[:200],
        "skip_list_pages": bool(body.get("skip_list_pages", False)),
    }
    job_id = jobs.start_discovery(params)
    return jsonify({"job_id": job_id})


@app.post("/api/dorks")
def dorks():
    """Run a dork query (inurl:, intitle:, filetype:...) on several engines at once."""
    body = request.get_json(silent=True) or {}
    query = str(body.get("query") or "").strip()
    if not query:
        return jsonify({"error": "query required"}), 400
    engines = [e for e in (body.get("engines") or ["ddg", "bing", "google"]) if e in ENGINE_LABELS]
    if not engines:
        engines = ["ddg"]
    limit = _int(body.get("limit"), 20, 5, 100)
    pages = _int(body.get("pages"), 1, 1, 50)
    target = _int(body.get("target"), 0, 0, 10000)
    region = str(body.get("region") or "wt-wt")[:12]
    urls, errors = dork_search(query, engines, limit, region=region, pages=pages)
    collected = len(urls)
    if target:
        urls = urls[:target]
    return jsonify({
        "query": query,
        "count": len(urls),
        "collected": collected,
        "target": target,
        "urls": urls,
        "errors": errors,
    })


@app.route("/api/dork-sites", methods=["GET", "POST"])
def dork_sites():
    """Saved URLs from dork searches (Dork sites tab)."""
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "")
        dork = str(body.get("dork") or "")[:200]
        engine = str(body.get("engine") or "")[:40]
        added = 0
        for line in text.replace(",", "\n").splitlines():
            line = line.strip()
            if not line.startswith(("http://", "https://")):
                continue
            host = parse_host(line)
            if not host:
                continue
            if db.add_dork_site(line.split("#", 1)[0], host, dork, engine):
                added += 1
        return jsonify({"added": added})
    args = request.args
    rows, total = db.list_dork_sites(
        q=args.get("q", "").strip(),
        limit=_int(args.get("limit"), 50, 1, 500),
        offset=_int(args.get("offset"), 0, 0),
    )
    return jsonify({"rows": rows, "total": total})


@app.delete("/api/dork-sites/<int:dork_id>")
def delete_dork_site(dork_id):
    db.delete_dork_site(dork_id)
    return jsonify({"deleted": dork_id})


@app.post("/api/dork-sites/clear")
def clear_dork_sites():
    return jsonify({"deleted": db.clear_dork_sites()})


@app.post("/api/scan")
def scan():
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") or []
    if not ids and body.get("status"):
        rows, _ = db.list_sites(status=str(body["status"]), limit=200)
        ids = [r["id"] for r in rows]
    if not ids:
        return jsonify({"error": "no sites selected"}), 400
    job_id = jobs.start_rescan([int(i) for i in ids][:200])
    return jsonify({"job_id": job_id})


@app.post("/api/reclassify")
def reclassify():
    return jsonify({"job_id": jobs.start_reclassify({})})


@app.get("/api/engines")
def engines_api():
    return jsonify({
        "engines": db.engine_stats(),
        "runs": db.recent_engine_runs(30),
        "labels": ENGINE_LABELS,
    })


@app.post("/api/engines/test")
def engines_test():
    body = request.get_json(silent=True) or {}
    query = str(body.get("query") or "").strip()
    if not query:
        return jsonify({"error": "query required"}), 400
    params = {
        "query": query[:120],
        "limit": _int(body.get("limit"), 5, 3, 20),
        "region": str(body.get("region", "wt-wt") or "wt-wt"),
        "engines": [e for e in (body.get("engines") or list(ENGINE_LABELS)) if e in ENGINE_LABELS],
    }
    job_id = jobs.start_engine_test(params)
    return jsonify({"job_id": job_id})


@app.get("/api/proxies")
def proxies_api():
    pool = get_pool()
    stats = pool.stats()
    return jsonify({
        "proxies": stats,
        "total": len(stats),
        "alive": sum(1 for p in stats if p["enabled"] and p["successes"] > p["failures"]),
        "direct": os.environ.get("RESEARCHER_PROXY_ONLY", "0") != "1",
        "proxy_only": os.environ.get("RESEARCHER_PROXY_ONLY", "0") == "1",
        "attempts": _int(os.environ.get("RESEARCHER_PROXY_ATTEMPTS"), 3, 1, 10),
        "file": os.environ.get("RESEARCHER_PROXY_FILE") or "proxies.txt",
    })


@app.post("/api/proxies")
def proxies_add():
    body = request.get_json(silent=True) or {}
    raw = str(body.get("url") or "").strip()
    if not raw:
        return jsonify({"error": "proxy url required"}), 400
    added, message = get_pool().add(raw)
    return jsonify({"added": added, "message": message, "proxies": get_pool().stats()})


@app.post("/api/proxies/remove")
def proxies_remove():
    body = request.get_json(silent=True) or {}
    raw = str(body.get("url") or "").strip()
    if not raw:
        return jsonify({"error": "proxy url required"}), 400
    # The panel receives a masked URL; match it back to the real entry.
    pool = get_pool()
    target = raw
    if "***" in raw:
        for row in pool.stats():
            if row["url"] == raw:
                target = pool._raw_for_public(raw)
                break
    removed = pool.remove(target)
    return jsonify({"removed": removed, "proxies": pool.stats()})


@app.post("/api/proxies/toggle")
def proxies_toggle():
    body = request.get_json(silent=True) or {}
    raw = str(body.get("url") or "").strip()
    enabled = bool(body.get("enabled", True))
    pool = get_pool()
    target = raw
    if "***" in raw:
        target = pool._raw_for_public(raw)
    return jsonify({"ok": pool.set_enabled(target, enabled), "proxies": pool.stats()})


@app.post("/api/proxies/test")
def proxies_test():
    body = request.get_json(silent=True) or {}
    params = {"url": str(body.get("url") or "").strip()[:300]}
    job_id = jobs.start_proxy_test(params)
    return jsonify({"job_id": job_id})


@app.post("/api/proxies/fetch")
def proxies_fetch():
    body = request.get_json(silent=True) or {}
    params = {"limit": _int(body.get("limit"), 500, 10, 5000)}
    job_id = jobs.start_proxy_fetch(params)
    return jsonify({"job_id": job_id})


@app.get("/api/jobs")
def list_jobs():
    return jsonify(db.recent_jobs(20))


@app.get("/api/jobs/<job_id>")
def get_job(job_id):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    return jsonify(job)


@app.delete("/api/jobs")
def clear_jobs():
    """Delete the job history. Running jobs are kept unless keep_running is false."""
    body = request.get_json(silent=True) or {}
    keep = body.get("keep_running", True)
    keep = True if keep is None else bool(keep)
    deleted = db.delete_jobs(keep_running=keep)
    return jsonify({"deleted": deleted, "kept_running": keep})


@app.route("/api/categories", methods=["GET", "POST"])
def categories():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        name = str(body.get("name", "")).strip().lower()[:40]
        if not name:
            return jsonify({"error": "name required"}), 400
        created = db.ensure_category(name, str(body.get("description", ""))[:200],
                                     _int(body.get("weight"), 5, -10, 20))
        return jsonify({"created": created, "categories": db.categories()})
    return jsonify(db.categories())


@app.delete("/api/categories/<name>")
def delete_category(name):
    db.delete_category(name)
    return jsonify(db.categories())


@app.get("/api/export.csv")
def export_csv():
    args = request.args
    rows = db.export_rows(
        q=args.get("q", "").strip(),
        category=args.get("category", "all"),
        language=args.get("language", "all"),
        status=args.get("status", "all"),
        min_rank=_int(args.get("min_rank"), 0, 0, 100),
        sort=args.get("sort", "rank"),
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "domain", "url", "title", "tagline", "category", "subcategory", "language",
        "country", "rank", "status", "http_status", "server", "generator", "tags",
        "source", "query", "notes", "first_seen", "last_checked",
    ])
    for r in rows:
        writer.writerow([
            r.get("domain"), r.get("url"), r.get("title"), r.get("tagline"),
            r.get("category"), r.get("subcategory"), r.get("language"),
            r.get("country"), r.get("rank"), r.get("status"), r.get("http_status"),
            r.get("server"), r.get("generator"), r.get("tags"), r.get("source"),
            r.get("query"), r.get("notes"), r.get("first_seen"), r.get("last_checked"),
        ])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=researcher-export.csv"},
    )


def _auto_fetch_if_unhealthy() -> None:
    """Fetch free proxies when the pool has too few healthy entries."""
    if os.environ.get("RESEARCHER_AUTO_PROXY_FETCH", "1") == "0":
        return
    pool = get_pool()
    healthy = [p for p in pool.stats() if p["enabled"] and p["successes"] > p["failures"]]
    minimum = _int(os.environ.get("RESEARCHER_PROXY_MIN_HEALTHY"), 5, 1, 100)
    if len(healthy) >= minimum:
        return
    # Do not stack fetch jobs.
    if any(j["kind"] == "proxyfetch" and j["status"] == "running" for j in db.recent_jobs(15)):
        return
    limit = _int(os.environ.get("RESEARCHER_AUTO_PROXY_LIMIT"), 600, 50, 5000)
    jobs.start_proxy_fetch({"limit": limit, "auto": True})


def _proxy_keeper() -> None:
    """Background loop: refresh the proxy pool whenever it gets unhealthy."""
    import time

    time.sleep(2)
    while True:
        try:
            _auto_fetch_if_unhealthy()
        except Exception:
            pass
        minutes = _int(os.environ.get("RESEARCHER_PROXY_REFRESH_MIN"), 30, 5, 1440)
        time.sleep(minutes * 60)


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    if not os.environ.get("WERKZEUG_RUN_MAIN"):
        import threading

        threading.Thread(target=_proxy_keeper, daemon=True).start()
    if FROZEN and os.environ.get("RESEARCHER_OPEN_BROWSER", "1") != "0":
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    print(f"Researcher panel: http://{host}:{port}")
    print(f"Database: {DB_PATH}")
    app.run(host=host, port=port, debug=False, threaded=True)
