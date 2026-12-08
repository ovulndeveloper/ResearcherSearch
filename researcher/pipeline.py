"""Discovery + fetch + classify pipeline used by both the panel and the CLI."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from .classify import classify
from .db import Database
from .discover import SEARCHERS, expand_keywords, search_with_failover
from .extract import extract, signals_json
from .fetch import fetch, resolve_ip, robots_allowed, session_for_proxy
from .proxies import fetch_public_proxies, get_pool, test_proxy
from .util import is_junk, is_list_page, parse_host, split_domain

COUNTRY_BY_TLD = {
    "us": "US", "uk": "GB", "de": "DE", "fr": "FR", "nl": "NL", "ru": "RU",
    "cn": "CN", "jp": "JP", "in": "IN", "br": "BR", "au": "AU", "ca": "CA",
    "se": "SE", "ch": "CH", "it": "IT", "es": "ES", "pl": "PL", "ua": "UA",
    "tr": "TR", "ir": "IR", "il": "IL", "kr": "KR", "sg": "SG", "hk": "HK",
    "eu": "EU", "io": "IO", "me": "ME", "tv": "TV", "cc": "CC", "to": "TO",
}

def _env_workers(name: str, default: int, hi: int) -> int:
    try:
        return max(1, min(hi, int(os.environ.get(name, str(default)) or default)))
    except ValueError:
        return default


def _get_session():
    return session_for_proxy(None)


def _search_task(engine: str, query: str, limit: int, region: str, pages: int = 1):
    """Try direct, then rotate proxies when the engine is blocked."""
    return search_with_failover(engine, query, limit, region, pages)


def country_for(root_domain: str) -> str:
    suffix = root_domain.rsplit(".", 1)[-1].lower() if "." in root_domain else ""
    return COUNTRY_BY_TLD.get(suffix, "")


def guess_url(domain: str) -> str:
    return f"https://{domain}"


def process_site(db: Database, site: dict) -> str:
    """Fetch one site, classify it, store the result. Returns a short status string."""
    domain = site["domain"]
    url = site.get("url") or guess_url(domain)
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    if not robots_allowed(url):
        db.update_site(domain, status="blocked", last_checked=_now(),
                       signals=json.dumps({"error": "blocked by robots.txt"}))
        return "blocked"

    result = fetch(url, _get_session())
    if not result["ok"] and url.startswith("https://"):
        http_url = "http://" + url[8:]
        alt = fetch(http_url, _get_session())
        if alt["ok"]:
            result = alt

    if not result["ok"]:
        payload = {"error": result.get("error") or f"HTTP {result.get('status')}"}
        db.update_site(
            domain,
            status="failed",
            http_status=result.get("status", 0),
            server=(result.get("server") or "")[:120],
            signals=json.dumps(payload),
            last_checked=_now(),
        )
        return "failed"

    data = extract(result["html"], result["final_url"], result.get("server", ""), result.get("content_type", ""))
    data["url"] = result["final_url"]
    try:
        cls = classify(site, data)
    except Exception as exc:  # classifier should never break the pipeline
        cls = {"category": "unclassified", "subcategory": "", "tags": "", "rank": 11,
               "matched": {}, "category_confidence": 0.0}
        data.setdefault("signals", {})["classify_error"] = str(exc)[:120]

    signals = data.get("signals", {}) or {}
    signals["category_matches"] = cls.get("matched", {})
    signals["category_confidence"] = cls.get("category_confidence", 0)

    root, _suffix = split_domain(domain)
    if cls["category"] != "unclassified":
        db.ensure_category(cls["category"], "Auto-discovered category", 5, auto=True)

    db.update_site(
        domain,
        url=data["url"],
        title=data.get("title", "")[:300],
        tagline=data.get("tagline", "")[:400],
        description=data.get("description", "")[:600],
        language=(data.get("language") or "")[:12],
        country=country_for(root),
        category=cls["category"],
        subcategory=cls.get("subcategory", "")[:80],
        tags=cls.get("tags", ""),
        rank=cls.get("rank", 0),
        status="ready",
        http_status=result.get("status", 0),
        server=(data.get("server") or "")[:120],
        generator=(data.get("generator") or "")[:160],
        ip=resolve_ip(domain),
        signals=signals_json(signals),
        last_checked=_now(),
    )
    return "ready"


def _now() -> str:
    from .util import now_iso

    return now_iso()


def _domain_suffixes(raw: str) -> list[str]:
    """Parse ``.ir, .com, example.org`` into a list of suffixes."""
    out: list[str] = []
    for part in (raw or "").replace("\n", ",").replace(" ", ",").split(","):
        part = part.strip().lower().lstrip("*").lstrip(".")
        if part and part not in out:
            out.append(part)
    return out


def _host_allowed(host: str, suffixes: list[str]) -> bool:
    if not suffixes:
        return True
    host = (host or "").lower().rstrip(".")
    return any(host == suffix or host.endswith("." + suffix) for suffix in suffixes)


def collect_candidates(db: Database, queries, engines, per_query, log,
                       region: str = "", job_id: str = "", on_progress=None,
                       pages: int = 1, domain_filter: str = "",
                       skip_list_pages: bool = False) -> list[dict]:
    """Run search engines, insert new domains and record per-engine run stats."""
    if not queries:
        return []
    engines = [e for e in engines if e in SEARCHERS] or ["ddg"]
    suffixes = _domain_suffixes(domain_filter)
    if suffixes:
        log("domain filter: " + ", ".join("." + s if "." not in s else s for s in suffixes))
    found: list[tuple[str, str, str, str]] = []  # (url, host, engine, query)
    task_runs: list[dict] = []
    errors: list[str] = []

    tasks = [(engine, query) for query in queries for engine in engines]
    with ThreadPoolExecutor(max_workers=min(_env_workers("RESEARCHER_SEARCH_WORKERS", 8, 32), max(1, len(tasks)))) as pool:
        futures = {}
        started: dict[tuple[str, str], float] = {}
        for engine, query in tasks:
            started[(engine, query)] = time.time()
            futures[pool.submit(_search_task, engine, query, per_query, region, pages)] = (engine, query)

        for fut in as_completed(futures):
            engine, query = futures[fut]
            try:
                urls, err, used_proxy = fut.result()
            except Exception as exc:
                urls, err, used_proxy = [], str(exc)[:120], ""
            if err:
                errors.append(err)
            kept = 0
            for url in urls:
                host = parse_host(url)
                if not host or is_junk(url) or not _host_allowed(host, suffixes):
                    continue
                if skip_list_pages and is_list_page(url):
                    continue
                found.append((url, host, engine, query))
                kept += 1
            task_runs.append({
                "engine": engine,
                "query": query,
                "results": kept,
                "error": err or "",
                "duration_ms": int((time.time() - started[(engine, query)]) * 1000),
            })
            suffix = f" ({err})" if err else ""
            if not suffix and used_proxy:
                suffix = f" ({used_proxy})" if used_proxy.startswith("fallback:") else " (proxy)"
            log(f"{engine}: {kept} results for '{query[:60]}'" + suffix)
            if on_progress:
                on_progress()

    # De-duplicate by host, preserving the first result per host.
    seen, unique = set(), []
    for url, host, engine, query in found:
        if host in seen:
            continue
        seen.add(host)
        unique.append((url, host, engine, query))

    added = 0
    saved_by_run: dict[tuple[str, str], int] = {}
    new_rows: list[dict] = []
    for url, host, engine, query in unique:
        root, _ = split_domain(host)
        if db.add_site(host, root, url, engine, query):
            added += 1
            saved_by_run[(engine, query)] = saved_by_run.get((engine, query), 0) + 1
            new_rows.append({"domain": host, "url": url, "root_domain": root})

    # Record one engine_runs row per search task, now with the saved count.
    if job_id:
        for run in task_runs:
            db.log_engine_run(
                run["engine"], run["query"], run["results"],
                saved_by_run.get((run["engine"], run["query"]), 0),
                run["error"], run["duration_ms"], job_id,
            )

    log(f"{len(found)} raw results, {len(unique)} unique hosts, {added} new domains")
    if errors:
        log("warnings: " + " | ".join(sorted(set(errors))[:5]))
    return new_rows


def run_discovery_job(db: Database, job_id: str, params: dict) -> None:
    def log(line: str) -> None:
        db.append_job_log(job_id, line)

    try:
        queries = expand_keywords(params.get("queries", ""), bool(params.get("expand")))
        engines = params.get("engines") or ["ddg"]
        per_query = max(5, min(60, int(params.get("per_query", 15))))
        do_fetch = params.get("fetch", True)
        max_sites = max(1, min(1500, int(params.get("max_sites", 400))))
        pages = max(1, min(60, int(params.get("pages", 1) or 1)))
        domain_filter = str(params.get("domain_filter", "") or "")[:200]

        if not queries:
            db.update_job(job_id, status="error", message="No queries provided")
            return

        db.update_job(job_id, message=f"Searching {len(queries)} queries on {len(engines)} engines"
                                     + (f" ({pages} pages deep)..." if pages > 1 else "..."))
        fresh = collect_candidates(db, queries, engines, per_query, log,
                                   region=str(params.get("region", "wt-wt")),
                                   job_id=job_id, pages=pages,
                                   domain_filter=domain_filter,
                                   skip_list_pages=bool(params.get("skip_list_pages", False)))
        fresh = fresh[:max_sites]
        candidates = list(fresh)

        if do_fetch:
            # Pick up sites discovered by earlier jobs but never fetched.
            fresh_domains = {row["domain"] for row in fresh}
            backlog = [
                row for row in db.pending_sites(limit=max_sites, statuses=("new",))
                if row["domain"] not in fresh_domains
            ]
            room = max(0, max_sites - len(candidates))
            if backlog and room:
                candidates += backlog[:room]
                log(f"picked up {min(room, len(backlog))} unfinished site(s) from earlier jobs")

        if not do_fetch:
            db.update_job(job_id, status="done", total=len(candidates), done=len(candidates),
                          added=len(candidates), message=f"Added {len(candidates)} domains (no page fetch)")
            db.update_job(job_id, finished_at=_now())
            return

        total = len(candidates)
        if total == 0:
            db.update_job(job_id, status="done", total=0, done=0, added=0,
                          message="No new domains: engines returned nothing or every result was already stored.",
                          finished_at=_now())
            return
        db.update_job(job_id, total=total, message=f"Fetching and classifying {total} sites...")
        done = 0
        statuses: dict[str, int] = {}

        with ThreadPoolExecutor(max_workers=_env_workers("RESEARCHER_FETCH_WORKERS", 12, 64)) as pool:
            futures = {pool.submit(process_site, db, row): row["domain"] for row in candidates}
            for fut in as_completed(futures):
                domain = futures[fut]
                try:
                    status = fut.result()
                except Exception as exc:
                    status = "failed"
                    log(f"{domain}: error {str(exc)[:120]}")
                statuses[status] = statuses.get(status, 0) + 1
                done += 1
                if done % 5 == 0 or done == total:
                    db.update_job(job_id, done=done,
                                  message=f"{done}/{total} processed | " +
                                          ", ".join(f"{k}: {v}" for k, v in statuses.items()))

        db.update_job(
            job_id,
            status="done",
            done=total,
            added=total,
            message=(f"Finished. " + ", ".join(f"{k}: {v}" for k, v in statuses.items())),
            finished_at=_now(),
        )
        log("job finished")
    except Exception as exc:  # pragma: no cover - safety net
        db.update_job(job_id, status="error", message=f"Job failed: {str(exc)[:200]}", finished_at=_now())


def run_rescan_job(db: Database, job_id: str, site_ids: list[int]) -> None:
    sites = []
    for sid in site_ids:
        row = db.get_site(int(sid))
        if row:
            sites.append(row)
    db.update_job(job_id, total=len(sites), message=f"Re-scanning {len(sites)} sites...")
    done = 0
    for row in sites:
        try:
            process_site(db, row)
        except Exception:
            pass
        done += 1
        db.update_job(job_id, done=done)
    db.update_job(job_id, status="done", done=done, added=done,
                  message="Re-scan finished", finished_at=_now())


def run_reclassify_job(db: Database, job_id: str, params: dict) -> None:
    """Re-run the classifier on stored sites that have no category yet."""
    def log(line: str) -> None:
        db.append_job_log(job_id, line)

    try:
        rows = db.unclassified_sites()
        db.update_job(job_id, total=len(rows),
                      message=f"Re-classifying {len(rows)} unclassified sites...")
        changed = 0
        for index, row in enumerate(rows, 1):
            try:
                signals = json.loads(row.get("signals") or "{}")
            except ValueError:
                signals = {}
            extracted = {
                "url": row.get("url", ""),
                "title": row.get("title", ""),
                "tagline": row.get("tagline", ""),
                "description": row.get("description", ""),
                "generator": row.get("generator", ""),
                "signals": signals,
            }
            try:
                cls = classify(row, extracted)
            except Exception as exc:
                log(f"{row['domain']}: classify error {str(exc)[:80]}")
                continue
            if cls["category"] != "unclassified":
                db.update_site(row["domain"], category=cls["category"],
                               subcategory=cls["subcategory"], tags=cls["tags"],
                               rank=cls["rank"])
                changed += 1
                log(f"{row['domain']} -> {cls['category']} (rank {cls['rank']})")
            if index % 25 == 0 or index == len(rows):
                db.update_job(job_id, done=index, added=changed,
                              message=f"{index}/{len(rows)} checked | {changed} categorized")
        db.update_job(job_id, status="done", done=len(rows), added=changed,
                      message=f"Re-classified: {changed} of {len(rows)} unclassified sites got a category.",
                      finished_at=_now())
    except Exception as exc:  # pragma: no cover - safety net
        db.update_job(job_id, status="error", message=f"Re-classify failed: {str(exc)[:200]}",
                      finished_at=_now())


def run_engine_test_job(db: Database, job_id: str, params: dict) -> None:
    """Check every engine with one query, save new domains, record counts per engine."""
    def log(line: str) -> None:
        db.append_job_log(job_id, line)

    try:
        query = str(params.get("query") or "cyber security forum").strip()[:120]
        limit = max(3, min(20, int(params.get("limit", 5))))
        region = str(params.get("region", "wt-wt"))
        pages = max(1, min(60, int(params.get("pages", 1) or 1)))
        engines = [e for e in (params.get("engines") or list(SEARCHERS)) if e in SEARCHERS]
        if not engines or not query:
            db.update_job(job_id, status="error", message="Query and engines are required")
            return

        db.update_job(job_id, total=len(engines),
                      message=f"Checking {len(engines)} engines for '{query[:50]}'...")
        done = 0
        total_added = 0
        summary: list[str] = []

        with ThreadPoolExecutor(max_workers=min(4, len(engines))) as pool:
            futures = {}
            started: dict[str, float] = {}
            for engine in engines:
                started[engine] = time.time()
                futures[pool.submit(_search_task, engine, query, limit, region, pages)] = engine

            for fut in as_completed(futures):
                engine = futures[fut]
                try:
                    urls, err, used_proxy = fut.result()
                except Exception as exc:
                    urls, err, used_proxy = [], str(exc)[:120], ""

                kept, added = 0, 0
                for url in urls:
                    host = parse_host(url)
                    if not host or is_junk(url):
                        continue
                    kept += 1
                    root, _ = split_domain(host)
                    if db.add_site(host, root, url, engine, query):
                        added += 1
                total_added += added
                duration = int((time.time() - started[engine]) * 1000)
                db.log_engine_run(engine, query, kept, added, err or "", duration, job_id)
                done += 1
                tag = f"{engine}: {kept} found, {added} new"
                if used_proxy and urls:
                    tag += f" ({used_proxy})" if used_proxy.startswith("fallback:") else " (via proxy)"
                if err:
                    tag += f" (error: {err[:60]})"
                summary.append(tag)
                log(tag)
                db.update_job(job_id, done=done, added=total_added, message=" | ".join(summary[-4:]))

        db.update_job(
            job_id, status="done", done=done, added=total_added,
            message=f"Checked {done} engines, saved {total_added} new domain(s). " + " | ".join(summary),
            finished_at=_now(),
        )
        log("engine check finished")
    except Exception as exc:  # pragma: no cover - safety net
        db.update_job(job_id, status="error", message=f"Engine check failed: {str(exc)[:200]}",
                      finished_at=_now())


def run_proxy_test_job(db: Database, job_id: str, params: dict) -> None:
    """Check every proxy in the pool through a tiny IP echo service."""
    def log(line: str) -> None:
        db.append_job_log(job_id, line)

    try:
        pool = get_pool()
        only = str(params.get("url") or "").strip()
        entries = [only] if only else pool.urls()
        if not entries:
            db.update_job(job_id, status="done", message="No proxies configured.",
                          finished_at=_now())
            return
        db.update_job(job_id, total=len(entries), message=f"Testing {len(entries)} proxies...")
        done, alive, dead = 0, 0, 0
        with ThreadPoolExecutor(max_workers=min(96, len(entries))) as executor:
            futures = {executor.submit(test_proxy, url): url for url in entries}
            for fut in as_completed(futures):
                url = futures[fut]
                result = fut.result()
                pool.report(url, result["ok"], result["error"], result["latency_ms"])
                done += 1
                if result["ok"]:
                    alive += 1
                    log(f"OK   {url} -> {result['ip']} ({result['latency_ms']} ms)")
                else:
                    dead += 1
                    log(f"DEAD {url} -> {result['error'][:80]}")
                db.update_job(job_id, done=done,
                              message=f"{done}/{len(entries)} tested | {alive} alive, {dead} dead")
        db.update_job(job_id, status="done", done=done,
                      message=f"Proxy test finished: {alive} alive, {dead} dead.",
                      finished_at=_now())
    except Exception as exc:  # pragma: no cover - safety net
        db.update_job(job_id, status="error", message=f"Proxy test failed: {str(exc)[:200]}",
                      finished_at=_now())


def run_proxy_fetch_job(db: Database, job_id: str, params: dict) -> None:
    """Download free proxy lists, test them all at once and keep the working ones."""
    def log(line: str) -> None:
        db.append_job_log(job_id, line)

    try:
        limit = max(10, min(5000, int(params.get("limit", 500))))
        pool = get_pool()
        db.update_job(job_id, message="Downloading public proxy lists...")
        found, errors = fetch_public_proxies(limit)
        for err in errors:
            log(f"list warning: {err}")
        log(f"{len(found)} candidate proxies downloaded")

        if not found:
            db.update_job(job_id, status="done",
                          message="No public proxies could be downloaded (lists blocked?).",
                          finished_at=_now())
            return

        workers = min(96, len(found))
        db.update_job(job_id, total=len(found),
                      message=f"Testing {len(found)} candidates with {workers} workers...")
        working: list[tuple[int, str]] = []
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(test_proxy, url, 8): url for url in found}
            for index, fut in enumerate(as_completed(futures), 1):
                url = futures[fut]
                result = fut.result()
                if result["ok"]:
                    working.append((result["latency_ms"], url))
                if index % 25 == 0 or index == len(found):
                    db.update_job(job_id, done=index,
                                  message=f"{index}/{len(found)} tested | {len(working)} working")
        working.sort()
        for latency, url in working:
            pool.add(url)
            pool.report(url, True, latency_ms=latency)
        for latency, url in working[:15]:
            log(f"OK   {url} ({latency} ms)")
        db.update_job(job_id, status="done", done=len(found), added=len(working),
                      message=f"Added {len(working)} working proxies out of {len(found)} candidates.",
                      finished_at=_now())
    except Exception as exc:  # pragma: no cover - safety net
        db.update_job(job_id, status="error", message=f"Proxy fetch failed: {str(exc)[:200]}",
                      finished_at=_now())


class JobManager:
    def __init__(self, db: Database):
        self.db = db
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def start_discovery(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "discovery", params)
        t = threading.Thread(target=run_discovery_job, args=(self.db, job_id, params), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id

    def start_rescan(self, site_ids: list[int]) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "rescan", {"ids": site_ids})
        t = threading.Thread(target=run_rescan_job, args=(self.db, job_id, site_ids), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id

    def start_reclassify(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "reclassify", params)
        t = threading.Thread(target=run_reclassify_job, args=(self.db, job_id, params), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id

    def start_engine_test(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "enginetest", params)
        t = threading.Thread(target=run_engine_test_job, args=(self.db, job_id, params), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id

    def start_proxy_test(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "proxytest", params)
        t = threading.Thread(target=run_proxy_test_job, args=(self.db, job_id, params), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id

    def start_proxy_fetch(self, params: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        self.db.create_job(job_id, "proxyfetch", params)
        t = threading.Thread(target=run_proxy_fetch_job, args=(self.db, job_id, params), daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()
        return job_id
