"""Command line interface for the researcher bot (headless mode)."""

from __future__ import annotations

import argparse
import json
import os
import sys

from researcher.db import Database
from researcher.discover import ENGINE_LABELS
from researcher.pipeline import JobManager, process_site
from researcher.proxies import fetch_public_proxies, get_pool, test_proxy
from researcher.util import parse_host, split_domain

DB_PATH = os.environ.get("RESEARCHER_DB", os.path.join(os.path.dirname(__file__), "data", "researcher.db"))


def _wait_job(db: Database, job_id: str) -> None:
    import time

    last = ""
    while True:
        job = db.get_job(job_id)
        if not job:
            break
        line = f"[{job['done']}/{job['total']}] {job['message']}"
        if line != last and job["message"]:
            print(line)
            last = line
        if job["status"] != "running":
            for entry in job.get("log", [])[-10:]:
                print("  -", entry)
            print(f"finished with status: {job['status']}")
            break
        time.sleep(1.5)


def cmd_discover(args, db: Database) -> None:
    queries = [q.strip() for q in args.queries.split(",") if q.strip()]
    engines = [e for e in args.engines if e in ENGINE_LABELS]
    params = {
        "queries": ",".join(queries),
        "engines": engines,
        "per_query": args.limit,
        "fetch": not args.no_fetch,
        "expand": args.expand,
        "max_sites": args.max,
        "region": args.region,
        "pages": args.pages,
        "domain_filter": args.domain,
    }
    manager = JobManager(db)
    job_id = manager.start_discovery(params)
    print(f"job {job_id} started ({len(queries)} queries, engines: {', '.join(engines)})")
    _wait_job(db, job_id)


def cmd_reclassify(args, db: Database) -> None:
    manager = JobManager(db)
    job_id = manager.start_reclassify({})
    print(f"re-classify {job_id} started")
    _wait_job(db, job_id)


def cmd_engines(args, db: Database) -> None:
    stats = db.engine_stats()
    print(f"{'ENGINE':<16} {'CHECKS':>6} {'FOUND':>6} {'SAVED':>6} {'ERR':>4}  LAST RUN")
    for s in stats:
        label = ENGINE_LABELS.get(s["engine"], s["engine"])
        print(f"{label:<16} {s['runs']:>6} {s['results']:>6} {s['saved']:>6} {s['errors']:>4}  {(s['last_run'] or '')[:19]}")
    if not stats:
        print("No engine checks yet. Run: python cli.py check-engines \"cyber security forum\"")
    runs = db.recent_engine_runs(15)
    if runs:
        print("\nrecent runs:")
        for r in runs:
            label = ENGINE_LABELS.get(r["engine"], r["engine"])
            print(f"  {r['created_at'][:19]}  {label:<12} found={r['results']:<3} new={r['new_sites']:<3} {r['status']:<6} {r['query'][:42]}")


def cmd_check_engines(args, db: Database) -> None:
    engines = [e for e in args.engines if e in ENGINE_LABELS]
    params = {"query": args.query, "limit": args.limit, "region": args.region,
              "pages": args.pages, "engines": engines}
    manager = JobManager(db)
    job_id = manager.start_engine_test(params)
    print(f"engine check {job_id} started ({len(engines)} engines, limit {args.limit})")
    _wait_job(db, job_id)


def cmd_proxies(args, db: Database) -> None:
    pool = get_pool()

    if args.add:
        added, message = pool.add(args.add)
        print(("added " if added else "note: ") + args.add + " — " + message)

    if args.remove:
        print("removed" if pool.remove(args.remove) else "not found", args.remove)

    if args.fetch:
        found, errors = fetch_public_proxies(args.limit)
        print(f"downloaded {len(found)} public proxies")
        for err in errors:
            print("  warning:", err)
        from concurrent.futures import ThreadPoolExecutor, as_completed

        working: list[tuple[int, str]] = []
        with ThreadPoolExecutor(max_workers=96) as executor:
            futures = {executor.submit(test_proxy, url, 8): url for url in found}
            for fut in as_completed(futures):
                url = futures[fut]
                result = fut.result()
                if result["ok"]:
                    working.append((result["latency_ms"], url))
        working.sort()
        for latency, url in working:
            pool.add(url)
            pool.report(url, True, latency_ms=latency)
        print(f"kept {len(working)} working proxies")

    targets = [args.test] if args.test else pool.urls()
    if args.test or args.check:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        if not targets:
            print("no proxies configured")
        else:
            print(f"testing {len(targets)} proxies...")
            with ThreadPoolExecutor(max_workers=min(96, len(targets))) as executor:
                futures = {executor.submit(test_proxy, url): url for url in targets}
                for fut in as_completed(futures):
                    url = futures[fut]
                    result = fut.result()
                    pool.report(url, result["ok"], result["error"], result["latency_ms"])
                    mark = "OK  " if result["ok"] else "DEAD"
                    detail = result["ip"] if result["ok"] else result["error"][:70]
                    print(f"  {mark} {url:<45} {result['latency_ms']:>5} ms  {detail}")

    stats = pool.stats()
    print(f"\n{'PROXY':<45} {'OK':>4} {'FAIL':>5} {'MS':>6}  STATUS")
    for row in stats:
        state = "enabled" if row["enabled"] else "disabled"
        if row["cooldown"]:
            state += f" (cooldown {row['cooldown']}s)"
        print(f"{row['url']:<45} {row['successes']:>4} {row['failures']:>5} "
              f"{row['latency_ms']:>6}  {state}")
    if not stats:
        print("No proxies configured. Add one with: python cli.py proxies --add host:port")


def cmd_add(args, db: Database) -> None:
    text = args.text
    if os.path.isfile(text):
        text = open(text, encoding="utf-8", errors="replace").read()
    added = 0
    for line in text.replace(",", "\n").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        host = parse_host(line)
        if not host:
            continue
        root, _ = split_domain(host)
        url = line if line.startswith(("http://", "https://")) else f"https://{host}"
        if db.add_site(host, root, url, "cli", ""):
            added += 1
            print("added", host)
    print(f"{added} new domain(s)")

    if added and not args.no_scan:
        for row in db.pending_sites(limit=added * 3):
            status = process_site(db, row)
            print(f"  {row['domain']}: {status}")


def cmd_list(args, db: Database) -> None:
    rows, total = db.list_sites(
        q=args.q or "", category=args.category or "all",
        language=args.language or "all", status=args.status or "all",
        min_rank=args.min_rank, sort=args.sort, limit=args.limit, offset=0,
    )
    print(f"{total} site(s) match\n")
    print(f"{'RANK':<5} {'CATEGORY':<14} {'LANG':<6} {'STATUS':<8} DOMAIN / TAGLINE")
    for r in rows:
        tagline = (r["tagline"] or r["title"] or "")[:80]
        print(f"{r['rank']:<5} {r['category'][:14]:<14} {(r['language'] or '?')[:6]:<6} {r['status']:<8} {r['domain']}")
        if tagline:
            print(f"{'':<36}{tagline}")
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))


def cmd_rescan(args, db: Database) -> None:
    rows, _ = db.list_sites(status=args.status, limit=args.limit)
    if not rows:
        print("no sites to rescan")
        return
    for row in rows:
        print(f"{row['domain']} …", end=" ", flush=True)
        print(process_site(db, row))


def cmd_stats(db: Database) -> None:
    stats = db.stats()
    print(f"total: {stats['total']}  ready: {stats['ready']}  failed: {stats['failed']}  avg rank: {stats['avg_rank']}")
    print("\ncategories:")
    for c in stats["categories"]:
        print(f"  {c['category']:<16} {c['n']}")
    print("\nlanguages:")
    for l in stats["languages"]:
        print(f"  {l['language'] or '?':<8} {l['n']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Researcher bot — find, classify and store websites.")
    parser.add_argument("--db", default=DB_PATH, help="path to the SQLite database")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("discover", help="search the web for new websites")
    p.add_argument("queries", help="comma separated search queries")
    p.add_argument("--engines", nargs="+", default=["ddg", "bing"], choices=list(ENGINE_LABELS))
    p.add_argument("--limit", type=int, default=10, help="results per query per engine")
    p.add_argument("--max", type=int, default=200, help="max sites per job")
    p.add_argument("--expand", action="store_true", help="add forum/directory/shop variants")
    p.add_argument("--region", default="wt-wt", help="result region, e.g. in-en, us-en, de-de")
    p.add_argument("--pages", type=int, default=1, help="deep search: result pages per engine (1-60)")
    p.add_argument("--domain", default="", help="keep only these domains/TLDs, e.g. '.ir,.com,example.org'")
    p.add_argument("--no-fetch", action="store_true", help="only collect domains, do not fetch pages")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("add", help="add domains manually (text or a file)")
    p.add_argument("text")
    p.add_argument("--no-scan", action="store_true")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="list stored sites")
    p.add_argument("--q", default="")
    p.add_argument("--category", default="")
    p.add_argument("--language", default="")
    p.add_argument("--status", default="")
    p.add_argument("--min-rank", type=int, default=0)
    p.add_argument("--sort", default="rank", choices=["rank", "rank_asc", "new", "checked", "domain"])
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("rescan", help="re-fetch sites (default: failed)")
    p.add_argument("--status", default="failed")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_rescan)

    p = sub.add_parser("engines", help="show per-engine check statistics")
    p.set_defaults(func=cmd_engines)

    p = sub.add_parser("reclassify", help="detect categories again for unclassified sites")
    p.set_defaults(func=cmd_reclassify)

    p = sub.add_parser("check-engines", help="search every engine once and save the results")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--pages", type=int, default=1, help="pages per engine (deep)")
    p.add_argument("--region", default="wt-wt")
    p.add_argument("--engines", nargs="+", default=list(ENGINE_LABELS), choices=list(ENGINE_LABELS))
    p.set_defaults(func=cmd_check_engines)

    p = sub.add_parser("proxies", help="manage the proxy pool (add/remove/test/fetch)")
    p.add_argument("--add", metavar="PROXY", help="add host:port or http://user:pass@host:port")
    p.add_argument("--remove", metavar="PROXY", help="remove a proxy")
    p.add_argument("--test", metavar="PROXY", help="test one proxy")
    p.add_argument("--check", action="store_true", help="test every configured proxy")
    p.add_argument("--fetch", action="store_true", help="download public lists and keep working proxies")
    p.add_argument("--limit", type=int, default=500, help="max proxies to download/test (default 500)")
    p.set_defaults(func=cmd_proxies)

    p = sub.add_parser("stats", help="show database statistics")
    p.set_defaults(func=cmd_stats)

    args = parser.parse_args(argv)
    db = Database(args.db)

    if args.command == "stats":
        cmd_stats(db)
    else:
        args.func(args, db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
