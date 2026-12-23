# Scaling lab (AC13)

1. Create the throwaway database (it refuses to touch the database in `.env`):
   ```powershell
   .\.venv\Scripts\python.exe loadtest\prepare_db.py --db snip_load --links 200
   ```
2. Start the API against it (PowerShell, from the project root):
   ```powershell
   $env:DATABASE_URL = (Get-Content .env | Select-String '^DATABASE_URL=').ToString().Split('=',2)[1] -replace '/[^/]+$','/snip_load'
   $env:REDIS_DB = '14'   # counters and link cache of the lab; the script flushes this database before each level
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8103 --no-access-log --log-level warning
   ```
3. Run the levels (use `USERS:SECONDS:MODE`, mode `many` = many links + many IPs, `one` = one link + one IP):
   ```powershell
   .\.venv\Scripts\python.exe loadtest\load_test.py --levels 10:60:many 100:60:one 500:60:many 1000:300:many
   ```
   The script prints one JSON object per level and writes `loadtest/results.json`. See `REPORT.md` for the last run.

Queries to run in pgAdmin during a run (from the PRD):
```sql
SELECT wait_event_type, wait_event, count(*) FROM pg_stat_activity GROUP BY 1,2;
SELECT relname, n_live_tup, n_dead_tup, last_autovacuum FROM pg_stat_user_tables WHERE relname = 'clicks';
```
The rate-limit counters live in Redis now (`rl:<key>:<window>`), so there is no `rate_limits` table to inspect. In Redis:
```powershell
redis-cli -n 14 dbsize
redis-cli -n 14 --scan --pattern "rl:ip:*" | Select-Object -First 5
redis-cli -n 14 info stats | Select-String instantaneous_ops_per_sec
```
