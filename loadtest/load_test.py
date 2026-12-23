"""
Scaling-lab load script (PRD section 12, AC13).

Hits the public redirect GET /<code> with N concurrent virtual users (threads), watches
Postgres while it runs and prints a markdown report row per level.

    python loadtest/load_test.py --base http://127.0.0.1:8103 --db snip_load \
        --levels 10:20:many 100:20:one 500:20:many 1000:30:many

A level is  USERS:SECONDS:MODE  where MODE is
  many  - many links, many source IPs (a different X-Forwarded-For per request)
  one   - one link, one source IP (run 2: one hot counter row)

The API must trust this machine as a proxy (TRUSTED_PROXIES contains 127.0.0.1,
the default) so X-Forwarded-For selects the "client" IP.
"""
import argparse
import http.client
import json
import os
import random
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlparse

import psycopg2
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
BROWSER_UA = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126 Mobile Safari/537.36"


def db_conn(dbname: str):
    env = dotenv_values(ROOT / ".env")
    u = urlparse(env["MIGRATION_DATABASE_URL"].replace("+psycopg2", ""))
    c = psycopg2.connect(host=u.hostname, port=u.port, user=unquote(u.username),
                         password=unquote(u.password), dbname=dbname)
    c.autocommit = True
    return c


class DbSampler(threading.Thread):
    """Samples pg_stat_activity once a second while a level runs."""

    def __init__(self, dbname: str):
        super().__init__(daemon=True)
        self.conn = db_conn(dbname)
        self.dbname = dbname
        self.stop = threading.Event()
        self.max_connections = 0
        self.max_active = 0
        self.waits: Counter = Counter()
        self.samples = 0

    def run(self):
        cur = self.conn.cursor()
        while not self.stop.is_set():
            cur.execute(
                "SELECT state, wait_event_type, wait_event FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid() AND backend_type = 'client backend'",
                (self.dbname,),
            )
            rows = cur.fetchall()
            self.samples += 1
            self.max_connections = max(self.max_connections, len(rows))
            self.max_active = max(self.max_active, sum(1 for r in rows if r[0] == "active"))
            for _, wtype, wevent in rows:
                if wtype in ("Lock", "LWLock", "IPC"):
                    self.waits[f"{wtype}:{wevent}"] += 1
            self.stop.wait(1.0)


def redis_client(db_index=14):
    import redis
    return redis.Redis(host="localhost", port=6379, db=db_index, decode_responses=True)


def table_stats(conn):
    cur = conn.cursor()
    cur.execute("SELECT relname, n_live_tup, n_dead_tup, coalesce(last_autovacuum::text, '-') "
                "FROM pg_stat_user_tables WHERE relname = 'clicks'")
    stats = {r[0]: {"live": r[1], "dead": r[2], "autovacuum": r[3]} for r in cur.fetchall()}
    cur.execute("SELECT count(*) FROM clicks")
    stats["clicks"]["live"] = cur.fetchone()[0]   # exact, not the lagging estimate
    cur.execute("SELECT pg_total_relation_size('clicks'), pg_current_wal_lsn()")
    ck, lsn = cur.fetchone()
    return stats, 0, ck, lsn


def counts(conn):
    """(click rows, highest rate-limit counter in Redis)."""
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM clicks")
    rc = redis_client()
    top = 0
    for key in rc.scan_iter("rl:*"):
        top = max(top, int(rc.get(key) or 0))
    return cur.fetchone()[0], top


def pct(sorted_values, p):
    if not sorted_values:
        return 0.0
    return sorted_values[min(len(sorted_values) - 1, int(len(sorted_values) * p))]


def run_level(base, users, seconds, mode, codes, db):
    conn = db_conn(db)
    conn.cursor().execute("TRUNCATE clicks RESTART IDENTITY")
    conn.cursor().execute("VACUUM (ANALYZE) clicks")
    redis_client().flushdb()
    clicks_before, _ = counts(conn)
    _, _, _, lsn0 = table_stats(conn)

    sampler = DbSampler(db)
    sampler.start()

    host, port = urlparse(base).hostname, urlparse(base).port or 80
    per_user_lat: list[list[float]] = [[] for _ in range(users)]
    per_user_status: list[Counter] = [Counter() for _ in range(users)]
    per_user_err: list[Counter] = [Counter() for _ in range(users)]
    ready = threading.Barrier(users + 1)
    stop_at = [0.0]

    # Threads + the standard library client: an asyncio/httpx generator topped
    # out near 100 req/s on Windows and would have measured itself, not the API.
    def user(idx: int):
        rng = random.Random(idx)
        conn_ = http.client.HTTPConnection(host, port, timeout=60)
        ready.wait()
        while time.perf_counter() < stop_at[0]:
            if mode == "one":
                code, ip = "hot-link", "203.0.113.7"
            else:
                code = rng.choice(codes)
                ip = f"{rng.randint(11, 220)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
            t0 = time.perf_counter()
            try:
                conn_.request("GET", f"/{code}", headers={"X-Forwarded-For": ip, "User-Agent": BROWSER_UA})
                resp = conn_.getresponse()
                resp.read()
                per_user_lat[idx].append((time.perf_counter() - t0) * 1000)
                per_user_status[idx][resp.status] += 1
            except Exception as exc:
                per_user_err[idx][type(exc).__name__] += 1
                conn_.close()
                conn_ = http.client.HTTPConnection(host, port, timeout=60)

    threads = [threading.Thread(target=user, args=(i,), daemon=True) for i in range(users)]
    for t in threads:
        t.start()
    stop_at[0] = time.perf_counter() + seconds + 1.0   # +1s: all threads connect first
    ready.wait()
    started = time.perf_counter()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - started

    latencies = [x for lst in per_user_lat for x in lst]
    statuses: Counter = sum(per_user_status, Counter())
    errors: Counter = sum(per_user_err, Counter())
    redirects_302 = statuses.get(302, 0)

    sampler.stop.set()
    sampler.join(timeout=3)
    time.sleep(3.0)  # let the statistics collector catch up

    clicks_after, max_hits = counts(conn)
    stats, rl_size, ck_size, lsn1 = table_stats(conn)
    cur = conn.cursor()
    cur.execute("SELECT pg_wal_lsn_diff(%s, %s)", (lsn1, lsn0))
    wal_bytes = int(cur.fetchone()[0])
    conn.close()

    latencies.sort()
    total = len(latencies)
    return {
        "users": users, "mode": mode, "seconds": round(elapsed, 1),
        "requests": total, "rps": round(total / elapsed, 1),
        "p50_ms": round(pct(latencies, 0.50), 1), "p95_ms": round(pct(latencies, 0.95), 1),
        "p99_ms": round(pct(latencies, 0.99), 1), "max_ms": round(latencies[-1], 1) if latencies else 0,
        "statuses": dict(statuses), "errors": dict(errors),
        "redirects_302": redirects_302, "clicks_inserted": clicks_after - clicks_before,
        "db_connections_max": sampler.max_connections, "db_active_max": sampler.max_active,
        "lock_waits": dict(sampler.waits), "wait_samples": sampler.samples,
        "clicks": stats.get("clicks"), "clicks_size_kb": ck_size // 1024,
        "redis_keys": redis_client().dbsize(), "redis_used_kb": redis_client().info("memory")["used_memory"] // 1024,
        "wal_mb": round(wal_bytes / 1048576, 1), "max_counter_hits": max_hits,
    }


def fetch_codes(db):
    conn = db_conn(db)
    cur = conn.cursor()
    cur.execute("SELECT short_code FROM links WHERE short_code LIKE 'load%'")
    codes = [r[0] for r in cur.fetchall()]
    conn.close()
    return codes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8103")
    ap.add_argument("--db", default="snip_load")
    ap.add_argument("--levels", nargs="+", default=["10:20:many", "100:20:one", "500:20:many", "1000:30:many"])
    ap.add_argument("--out", default=str(ROOT / "loadtest" / "results.json"))
    args = ap.parse_args()

    codes = fetch_codes(args.db)
    results = []
    for spec in args.levels:
        users, seconds, mode = spec.split(":")
        print(f"--> {users} users, {seconds}s, {mode}", flush=True)
        res = run_level(args.base, int(users), int(seconds), mode, codes, args.db)
        print(json.dumps(res), flush=True)
        results.append(res)

    Path(args.out).write_text(json.dumps(results, indent=2))
    print(f"saved {args.out}")


if __name__ == "__main__":
    main()
