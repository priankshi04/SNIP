# Snip Module 2 - scaling-lab report (AC13)

> The first half is the **Postgres limiter** (Module 2). The last section, "Module 3: the same runs on Redis", repeats the four runs with the Redis limiter and link cache.

Run on 20 Dec 2026 with `loadtest/prepare_db.py` + `loadtest/load_test.py`. Raw numbers: `loadtest/results.json`.

**Setup.** One Windows 11 laptop (16 logical cores). One `uvicorn` worker (the project default), Postgres 16 on the same
machine, DB pool 20 (+5 overflow), 200 links + one `hot-link`. The load generator ran on the same machine (one thread per
virtual user, keep-alive connections, `GET /<code>`, no redirect follow, browser user agent). Each run starts with
`TRUNCATE rate_limits, clicks`. The clean-up job was not running.

**Deviations from the PRD, stated plainly.** Runs lasted 20-30 s, not 60 s / 5 min, so autovacuum and WAL numbers for
"1,000 users for 5 minutes" are not measured. The generator shares CPU with the API and Postgres. Run 5 (burst at :59/:00)
was not run. A first attempt with an asyncio/httpx generator topped out near 100 req/s *because of the generator*; those
numbers were thrown away and the generator was rewritten (see the note in `load_test.py`).

## Results

| Run | Load | Requests | Req/s | p50 | p95 | p99 | max | Status codes | DB conns (max) | Lock waits seen |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 10 users, many IPs, 200 links, 21 s | 10,617 | **505** | 19.7 ms | 24.1 ms | 26.4 ms | 38 ms | 302 x 10,617 | 21 | WALWrite (2 samples) |
| 2 | 100 users, **one IP, one link**, 21 s | 9,998 | 473 | 198 ms | 307 ms | 351 ms | 890 ms | 302 x 1,905, 429 x 8,093 | 26 | **transactionid 340, tuple 44** |
| 3 | 500 users, many IPs, 22 s | 10,211 | 467 | 1,051 ms | 1,150 ms | 4,077 ms | 4,965 ms | 302 x 10,211; 125 connection refused | 21 | WALWrite (1) |
| 4 | 1,000 users, many IPs, 33 s | 14,752 | 451 | 2,176 ms | 2,660 ms | 5,596 ms | 6,468 ms | 302 x 14,752; 1,207 connection refused | 26 | none |

DB connections include the load script's own monitoring connection (+1).

| Run | rate_limits rows / dead tuples | clicks rows / dead | rate_limits size | clicks size | WAL written | Highest counter |
|---|---|---|---|---|---|---|
| 1 | 11,017 / 0 | 10,617 / 0 | 1.6 MB | 2.9 MB | 11.1 MB | 52 |
| 2 | 2 / **460** | 1,905 / 0 | 0.3 MB | 0.7 MB | 3.4 MB | 8,393 |
| 3 | 10,411 / 94 | 10,211 / 0 | 1.6 MB | 2.9 MB | 10.9 MB | 72 |
| 4 | 15,116 / 12 | 14,752 / 0 | 2.3 MB | 4.1 MB | 15.4 MB | 90 |

### Acceptance checks seen in these runs
* **AC9** - in every run the number of `302` responses equals the number of rows added to `clicks` (10,617 / 1,905 / 10,211 / 14,752). Bots and HEAD requests are excluded by design.
* **AC10** - covered exactly by `tests/test_rate_limiting.py` (301st request from one IP gets 429 + `Retry-After`, another IP still gets 302, the counter row shows 301). Run 2 shows what happens at volume (below).

## Where it broke
1. **Throughput stops growing at ~450-500 req/s, already at 10 users.** More users only add queueing: latency rises
   linearly (p50 20 ms -> 1 s -> 2.2 s) while req/s stays flat. During a separate 12 s probe the API process used ~1.7 cores
   of CPU while Postgres never had more than 1-3 active backends in runs 1, 3 and 4. For spread-out traffic the limit on this
   laptop is the Python API process, not Postgres.
2. **One hot IP / one hot code breaks the limiter's guarantee.** In run 2 up to 23 of 26 pooled connections were waiting on
   the same `rate_limits` row (`Lock: transactionid` / `Lock: tuple`). Updates then took longer than the 100 ms limiter
   timeout, so the limiter **failed open**: 1,905 redirects were served although one IP is allowed 300 per minute (at most 600
   across the two windows the run touched). That is the PRD's fail-open rule working as written, and the reason a
   hot counter must not live in a row everyone updates. The same run left 460 dead tuples in a table with 2 live rows.
3. **Above ~500 simultaneous users new connections are refused** (125 in run 3, 1,207 in run 4: the listen backlog of a
   single worker). The requests that were accepted still returned correct 302s - no wrong redirects, no 5xx.
4. **Pool exhaustion is visible, not fatal:** the pool of 20 (+5) was full during run 2; requests queued for a connection
   instead of failing.

## Questions
**Q1 - why does one campus IP slow users on other IPs?** Every request from that IP updates the same
`ip:<addr>` row, so the updates queue on one row lock. Each waiting request holds a pooled database connection
(run 2: 23 of 26 busy), so requests from *other* IPs wait for a free connection too. Nothing about their own row is slow.

**Q2 - maximum redirects per second, and what limits it?** About 450-500 redirects/s on this laptop with one API worker
(each does two writes: counter + click). Many-IP traffic is limited by the API process's CPU (Python + SQLAlchemy per
request); with a single hot IP or code it is limited by **row locks** (run 2). Disk was not the limit: WAL was 11-15 MB per
run and only two `WALWrite` waits were seen. I could not read Postgres's own CPU use on Windows, so "CPU of the API" is
supported by the API's CPU time and Postgres's low active-backend count, not by a Postgres CPU number.

**Q3 - what happens to `rate_limits` if clean-up stops for a day?** Nothing breaks, the table only grows. Measured here:
about 1 row per request with random IPs, ~160 bytes per row including the index (15,116 rows = 2.3 MB). At 500 req/s a day is
~43 million rows, roughly 7 GB (estimate from those numbers), and lookups slow as the index and table bloat. Expired rows
are never read again, so correctness is unaffected.

**Q4 - would an UNLOGGED table help?** Yes for write cost: no WAL for the counters (only part of the WAL here, since clicks
are logged too), and no replication of counters. You lose the table's contents after a crash (counters restart from zero,
which only briefly lets extra requests through) and the table does not exist on a replica. Acceptable for counters, not for `clicks`.
It would not fix the row-lock queue in run 2.

**Q5 - which call to move out first?** The rate-limit counter: it is the write that serialises on a hot row. In Module 3
that becomes Redis `INCR` + `EXPIRE` (no row locks, no dead tuples, no clean-up job). Second the click insert (behind a queue,
Module 4), last the link lookup (a cache; it is a cheap indexed read and was never a bottleneck here).

## Re-run
See `loadtest/README.md` (create the database, start the API on port 8103, run the four levels; use 60 s / 300 s for the PRD durations).


---

# Module 3: the same runs on Redis (21 Dec 2026)

Same machine, same script, same levels and durations, one API worker, Postgres 16 and Redis 7.4 on the same laptop. Counters are Redis
sliding-window counters (one Lua call per counter, all counters of a request in one pipeline); the public link lookup is cached in Redis
for 60 s. The click insert is still a synchronous Postgres write until Module 4. Raw numbers: `loadtest/results_redis.json`.

| Run | Load | Postgres limiter: req/s, p50, p95 | **Redis limiter**: req/s, p50, p95 | Status codes (Redis) | Lock waits (Redis) |
|---|---|---|---|---|---|
| 1 | 10 users, many IPs | 505, 19.7 ms, 24.1 ms | **884**, 11.1 ms, 13.5 ms | 302 x 19,459 | none |
| 2 | 100 users, **one IP, one link** | 473, 198 ms, 307 ms | **1,411**, 69.9 ms, 75.2 ms | 302 x **300**, 429 x 30,821 | none |
| 3 | 500 users, many IPs | 467, 1,051 ms, 1,150 ms | **771**, 639 ms, 700 ms | 302 x 18,114, no refused | none |
| 4 | 1,000 users, many IPs | 451, 2,176 ms, 2,660 ms | **745**, 1,330 ms, 1,434 ms | 302 x 26,012; 659 refused | none |

## What changed
1. **The hot counter no longer breaks the limiter (run 2).** On Postgres, one IP was allowed 1,905 redirects in a run where the limit is 300 per
   minute, because the row-lock queue made the limiter time out and fail open (340 `transactionid` and 44 `tuple` waits, 460 dead tuples). On Redis the
   same run served **exactly 300** redirects and answered the other 30,821 requests with 429. There were no lock waits, no dead tuples, and the database
   was idle (`db_active_max` 0). Requests also got cheaper: a 429 is now one Redis call, so run 2 reached 1,411 req/s.
2. **Throughput for spread-out traffic rose by about 60-75%** (505 to 884 req/s at 10 users, 467 to 771 at 500, 451 to 745 at 1,000), because
   each redirect now costs one Postgres write instead of two, plus a cache read instead of a lookup. The remaining limit is the single Python API worker
   (latency still grows linearly with users while req/s stays flat); more API workers are the next lever, not Redis.
3. **No limiter clean-up and no dead rows.** The `rate_limits` table is gone. Counter keys expire by themselves (TTL = two windows): about
   19,859 / 18,714 / 26,612 keys used 3.5-4 MB of Redis in runs 1, 3 and 4. `clicks` is the only table that grows (0 dead tuples; autovacuum ran once in run 4).
4. **AC9 still holds:** 302 count equals click rows at every level (19,459 / 300 / 18,114 / 26,012).
5. **Connection refusals are lower** (0 at 500 users, 659 at 1,000, against 125 and 1,207): the same listen-backlog limit of a single worker, hit later because requests finish faster.

## What did not change
- The click insert is still synchronous in the request (Module 4 moves it behind a queue); it is now the only Postgres write per redirect and the next thing to move.
- One worker is still the ceiling for spread-out traffic.
- Run 5 (burst at :59 / :00) was not run. The sliding window removes the fixed-window double burst by design; `tests/test_rate_limiting.py::TestSlidingWindow` checks it with a controlled clock.
