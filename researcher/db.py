"""SQLite storage for discovered websites, categories and jobs."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager

from .util import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT DEFAULT '',
    weight      INTEGER NOT NULL DEFAULT 5,
    auto        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sites (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    domain       TEXT NOT NULL UNIQUE,
    root_domain  TEXT DEFAULT '',
    url          TEXT DEFAULT '',
    title        TEXT DEFAULT '',
    tagline      TEXT DEFAULT '',
    description  TEXT DEFAULT '',
    language     TEXT DEFAULT '',
    country      TEXT DEFAULT '',
    category     TEXT DEFAULT 'unclassified',
    subcategory  TEXT DEFAULT '',
    tags         TEXT DEFAULT '',
    rank         INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'new',
    http_status  INTEGER DEFAULT 0,
    server       TEXT DEFAULT '',
    generator    TEXT DEFAULT '',
    ip           TEXT DEFAULT '',
    signals      TEXT DEFAULT '{}',
    source       TEXT DEFAULT '',
    query        TEXT DEFAULT '',
    notes        TEXT DEFAULT '',
    bookmarked   INTEGER NOT NULL DEFAULT 0,
    viewed       INTEGER NOT NULL DEFAULT 0,
    viewed_at    TEXT DEFAULT '',
    first_seen   TEXT NOT NULL,
    last_checked TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sites_category ON sites(category);
CREATE INDEX IF NOT EXISTS idx_sites_language ON sites(language);
CREATE INDEX IF NOT EXISTS idx_sites_rank     ON sites(rank DESC);
CREATE INDEX IF NOT EXISTS idx_sites_status   ON sites(status);

CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    params      TEXT DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'running',
    total       INTEGER NOT NULL DEFAULT 0,
    done        INTEGER NOT NULL DEFAULT 0,
    added       INTEGER NOT NULL DEFAULT 0,
    message     TEXT DEFAULT '',
    log         TEXT DEFAULT '[]',
    created_at  TEXT NOT NULL,
    finished_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS engine_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT DEFAULT '',
    engine      TEXT NOT NULL,
    query       TEXT DEFAULT '',
    results     INTEGER NOT NULL DEFAULT 0,
    new_sites   INTEGER NOT NULL DEFAULT 0,
    error       TEXT DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'ok',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dork_sites (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    url        TEXT NOT NULL UNIQUE,
    host       TEXT DEFAULT '',
    dork       TEXT DEFAULT '',
    engine     TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dork_sites_host ON dork_sites(host);
CREATE INDEX IF NOT EXISTS idx_dork_sites_created ON dork_sites(created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_engine_runs_engine ON engine_runs(engine);
CREATE INDEX IF NOT EXISTS idx_engine_runs_created ON engine_runs(created_at DESC);
"""

# Applied to databases created before these columns existed.
MIGRATIONS = [
    "ALTER TABLE sites ADD COLUMN bookmarked INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE sites ADD COLUMN viewed INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE sites ADD COLUMN viewed_at TEXT DEFAULT ''",
]

BASE_CATEGORIES = [
    ("forum", "Discussion boards and community forums", 12),
    ("directory", "Indexes, link lists and curated resource directories", 12),
    ("shop", "Online stores selling hardware, tools or merch", 10),
    ("marketplace", "Multi-vendor marketplaces and classifieds", 9),
    ("ctf", "CTF platforms, labs, ranges and challenge sites", 14),
    ("docs", "Documentation, wikis and knowledge bases", 10),
    ("wiki", "Community wikis", 8),
    ("paste", "Paste sites, leaks and text dumps", 12),
    ("news", "News outlets and press", 6),
    ("vendor", "Security vendors and product companies", 8),
    ("company", "Company and corporate sites", 6),
    ("repo", "Code hosting and repositories", 6),
    ("tool", "Standalone tools, services and utilities", 8),
    ("education", "Universities, courses and training", 7),
    ("government", "Government, CERT and standards bodies", 7),
    ("social", "Social networks and profiles", 4),
    ("blog", "Personal or team blogs", -6),
    ("personal", "Personal homepages", -4),
    ("unclassified", "Not enough signals to classify yet", 0),
]


class Database:
    def __init__(self, path: str):
        self.path = path
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self.init()

    @contextmanager
    def _cursor(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self._cursor() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.executescript(SCHEMA)
            for statement in MIGRATIONS:
                try:
                    c.execute(statement)
                except sqlite3.OperationalError:
                    pass  # column already exists
            c.execute("CREATE INDEX IF NOT EXISTS idx_sites_bookmarked ON sites(bookmarked)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_sites_viewed ON sites(viewed)")
            for name, desc, weight in BASE_CATEGORIES:
                c.execute(
                    "INSERT OR IGNORE INTO categories(name, description, weight, auto, created_at)"
                    " VALUES (?, ?, ?, 0, ?)",
                    (name, desc, weight, now_iso()),
                )

    # ------------------------------------------------------------------ sites
    def add_site(self, domain: str, root_domain: str, url: str, source: str, query: str) -> int | None:
        """Insert a candidate. Returns the new row id, or None if it already exists."""
        with self._cursor() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO sites(domain, root_domain, url, source, query,"
                " first_seen, status) VALUES (?, ?, ?, ?, ?, ?, 'new')",
                (domain, root_domain, url, source, query, now_iso()),
            )
            return cur.lastrowid if cur.rowcount else None

    def update_site(self, domain: str, **fields) -> None:
        allowed = {
            "url", "title", "tagline", "description", "language", "country",
            "category", "subcategory", "tags", "rank", "status", "http_status",
            "server", "generator", "ip", "signals", "notes", "last_checked",
            "root_domain", "bookmarked", "viewed", "viewed_at",
        }
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._cursor() as c:
            c.execute(f"UPDATE sites SET {sets} WHERE domain = ?", (*fields.values(), domain))

    def get_site(self, site_id: int) -> dict | None:
        with self._cursor() as c:
            row = c.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
            return dict(row) if row else None

    def get_site_by_domain(self, domain: str) -> dict | None:
        with self._cursor() as c:
            row = c.execute("SELECT * FROM sites WHERE domain = ?", (domain,)).fetchone()
            return dict(row) if row else None

    def delete_site(self, site_id: int) -> None:
        with self._cursor() as c:
            c.execute("DELETE FROM sites WHERE id = ?", (site_id,))

    def delete_all_sites(self, keep_bookmarked: bool = True) -> int:
        """Delete every site. Bookmarked sites are kept when keep_bookmarked is set."""
        clause = " WHERE bookmarked = 0" if keep_bookmarked else ""
        with self._cursor() as c:
            cur = c.execute(f"DELETE FROM sites{clause}")
            return max(0, cur.rowcount)

    def pending_sites(self, limit: int = 500, statuses: tuple[str, ...] = ("new", "failed")) -> list[dict]:
        marks = ",".join("?" for _ in statuses)
        with self._cursor() as c:
            rows = c.execute(
                f"SELECT * FROM sites WHERE status IN ({marks}) ORDER BY id LIMIT ?",
                (*statuses, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def unclassified_sites(self, limit: int = 20000) -> list[dict]:
        with self._cursor() as c:
            rows = c.execute(
                "SELECT * FROM sites WHERE category = 'unclassified' ORDER BY id LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_sites(
        self,
        q: str = "",
        category: str = "",
        language: str = "",
        status: str = "",
        min_rank: int = 0,
        bookmarked: int | None = None,
        viewed: int | None = None,
        sort: str = "rank",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        where, params = [], []
        if q:
            like = f"%{q}%"
            where.append("(domain LIKE ? OR title LIKE ? OR tagline LIKE ? OR tags LIKE ? OR notes LIKE ?)")
            params += [like] * 5
        if category and category != "all":
            where.append("category = ?")
            params.append(category)
        if language and language != "all":
            where.append("language = ?")
            params.append(language)
        if status and status != "all":
            where.append("status = ?")
            params.append(status)
        if min_rank:
            where.append("rank >= ?")
            params.append(int(min_rank))
        if bookmarked is not None:
            where.append("bookmarked = ?")
            params.append(int(bookmarked))
        if viewed is not None:
            where.append("viewed = ?")
            params.append(int(viewed))
        clause = (" WHERE " + " AND ".join(where)) if where else ""

        order = {
            "rank": "rank DESC, id ASC",
            "rank_asc": "rank ASC, id ASC",
            "new": "id DESC",
            "checked": "last_checked DESC",
            "domain": "domain ASC",
        }.get(sort, "rank DESC, id ASC")

        with self._cursor() as c:
            total = c.execute(f"SELECT COUNT(*) FROM sites{clause}", params).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM sites{clause} ORDER BY {order} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

    def export_rows(self, **filters) -> list[dict]:
        rows, _ = self.list_sites(limit=100000, offset=0, **filters)
        return rows

    # ------------------------------------------------------------- categories
    def categories(self) -> list[dict]:
        with self._cursor() as c:
            rows = c.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM sites s WHERE s.category = c.name) AS count"
                " FROM categories c ORDER BY c.weight DESC, c.name ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def category_weight(self, name: str) -> int:
        with self._cursor() as c:
            row = c.execute("SELECT weight FROM categories WHERE name = ?", (name,)).fetchone()
            return int(row["weight"]) if row else 5

    def ensure_category(self, name: str, description: str = "", weight: int = 5,
                        auto: bool = False) -> bool:
        name = (name or "").strip().lower()
        if not name:
            return False
        with self._cursor() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO categories(name, description, weight, auto, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (name, description, weight, 1 if auto else 0, now_iso()),
            )
            return bool(cur.rowcount)

    def delete_category(self, name: str) -> None:
        if name in {c[0] for c in BASE_CATEGORIES}:
            return
        with self._cursor() as c:
            c.execute("DELETE FROM categories WHERE name = ?", (name,))
            c.execute("UPDATE sites SET category = 'unclassified' WHERE category = ?", (name,))

    # ------------------------------------------------------------------- jobs
    def create_job(self, job_id: str, kind: str, params: dict) -> None:
        with self._cursor() as c:
            c.execute(
                "INSERT INTO jobs(id, kind, params, status, created_at) VALUES (?, ?, ?, 'running', ?)",
                (job_id, kind, json.dumps(params), now_iso()),
            )

    def update_job(self, job_id: str, **fields) -> None:
        allowed = {"status", "total", "done", "added", "message", "log", "finished_at"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._cursor() as c:
            c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", (*fields.values(), job_id))

    def append_job_log(self, job_id: str, line: str) -> None:
        with self._cursor() as c:
            row = c.execute("SELECT log FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return
            log = json.loads(row["log"] or "[]")
            log.append(line)
            c.execute("UPDATE jobs SET log = ? WHERE id = ?", (json.dumps(log[-200:]), job_id))

    def get_job(self, job_id: str) -> dict | None:
        with self._cursor() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            job = dict(row)
            job["params"] = json.loads(job.get("params") or "{}")
            job["log"] = json.loads(job.get("log") or "[]")
            return job

    def recent_jobs(self, limit: int = 12) -> list[dict]:
        with self._cursor() as c:
            rows = c.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            out = []
            for r in rows:
                j = dict(r)
                j["params"] = json.loads(j.get("params") or "{}")
                j["log"] = json.loads(j.get("log") or "[]")[-20:]
                out.append(j)
            return out

    def delete_jobs(self, keep_running: bool = True) -> int:
        """Delete job history. Running jobs are kept by default."""
        clause = " WHERE status != 'running'" if keep_running else ""
        with self._cursor() as c:
            cur = c.execute(f"DELETE FROM jobs{clause}")
            return max(0, cur.rowcount)

    # ------------------------------------------------------------- dork sites
    def add_dork_site(self, url: str, host: str, dork: str = "", engine: str = "") -> int | None:
        """Save one URL found by a dork search. Returns the id, or None if already saved."""
        with self._cursor() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO dork_sites(url, host, dork, engine, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (url, host, dork, engine, now_iso()),
            )
            return cur.lastrowid if cur.rowcount else None

    def list_dork_sites(self, q: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        where, params = "", []
        if q:
            like = f"%{q}%"
            where = " WHERE url LIKE ? OR host LIKE ? OR dork LIKE ? OR engine LIKE ?"
            params = [like] * 4
        with self._cursor() as c:
            total = c.execute(f"SELECT COUNT(*) FROM dork_sites{where}", params).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM dork_sites{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

    def delete_dork_site(self, dork_id: int) -> None:
        with self._cursor() as c:
            c.execute("DELETE FROM dork_sites WHERE id = ?", (dork_id,))

    def clear_dork_sites(self) -> int:
        with self._cursor() as c:
            cur = c.execute("DELETE FROM dork_sites")
            return max(0, cur.rowcount)

    # ---------------------------------------------------------------- settings
    def all_settings(self) -> dict[str, str]:
        with self._cursor() as c:
            rows = c.execute("SELECT key, value FROM settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def get_setting(self, key: str, default: str = "") -> str:
        with self._cursor() as c:
            row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._cursor() as c:
            c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))

    def data_counts(self) -> dict:
        with self._cursor() as c:
            return {
                "sites": c.execute("SELECT COUNT(*) FROM sites").fetchone()[0],
                "jobs": c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
                "dork_sites": c.execute("SELECT COUNT(*) FROM dork_sites").fetchone()[0],
            }

    # ------------------------------------------------------------------ engine runs
    def log_engine_run(self, engine: str, query: str, results: int, new_sites: int,
                       error: str = "", duration_ms: int = 0, job_id: str = "") -> None:
        low = (error or "").lower()
        if not error:
            status = "empty" if results == 0 else "ok"
        elif low.startswith("blocked") or "blocked:" in low or "captcha" in low \
                or "verification" in low or "challenge" in low or "http 403" in low \
                or "http 429" in low:
            status = "blocked"
        else:
            status = "error"
        with self._cursor() as c:
            c.execute(
                "INSERT INTO engine_runs(job_id, engine, query, results, new_sites, error,"
                " status, duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, engine, query, int(results), int(new_sites), error or "",
                 status, int(duration_ms), now_iso()),
            )

    def engine_stats(self) -> list[dict]:
        with self._cursor() as c:
            rows = c.execute(
                "SELECT e.engine, COUNT(*) AS runs,"
                " COALESCE(SUM(e.results), 0) AS results,"
                " COALESCE(SUM(e.new_sites), 0) AS saved,"
                " COALESCE(SUM(CASE WHEN e.error != '' THEN 1 ELSE 0 END), 0) AS errors,"
                " MAX(e.created_at) AS last_run,"
                " (SELECT s.status FROM engine_runs s WHERE s.engine = e.engine"
                "  ORDER BY s.id DESC LIMIT 1) AS last_status,"
                " (SELECT s.error FROM engine_runs s WHERE s.engine = e.engine"
                "  ORDER BY s.id DESC LIMIT 1) AS last_error"
                " FROM engine_runs e GROUP BY e.engine"
            ).fetchall()
            return [dict(r) for r in rows]

    def recent_engine_runs(self, limit: int = 30) -> list[dict]:
        with self._cursor() as c:
            rows = c.execute(
                "SELECT * FROM engine_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        with self._cursor() as c:
            total = c.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
            fetched = c.execute("SELECT COUNT(*) FROM sites WHERE status = 'ready'").fetchone()[0]
            failed = c.execute("SELECT COUNT(*) FROM sites WHERE status = 'failed'").fetchone()[0]
            avg_rank = c.execute("SELECT COALESCE(AVG(rank), 0) FROM sites WHERE status='ready'").fetchone()[0]
            langs = c.execute(
                "SELECT language, COUNT(*) n FROM sites WHERE language != '' GROUP BY language"
                " ORDER BY n DESC LIMIT 20"
            ).fetchall()
            cats = c.execute(
                "SELECT category, COUNT(*) n FROM sites GROUP BY category ORDER BY n DESC"
            ).fetchall()
            sources = c.execute(
                "SELECT source, COUNT(*) n FROM sites WHERE source != '' GROUP BY source ORDER BY n DESC"
            ).fetchall()
            return {
                "total": total,
                "ready": fetched,
                "failed": failed,
                "avg_rank": round(float(avg_rank), 1),
                "languages": [dict(r) for r in langs],
                "categories": [dict(r) for r in cats],
                "sources": [dict(r) for r in sources],
            }
