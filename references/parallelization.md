# Parallelization & Cost

The numbers below were measured against a 90-creator Instagram cohort. They generalize to any cohort of 30–500 creators.

## Recommended batch size

**6 creators per sub-agent.** Each creator takes ~3–10 min wall-clock (Kimi nav + snapshot + bio-expand + WebFetch + maybe fallback search). 6 creators × 5 min average = 30 min per sub-agent — within a sub-agent's typical 30-min budget.

Larger batches (10+ per sub-agent) blow past the time budget and risk silent failures. Smaller batches (3 per sub-agent) waste the orchestrator's overhead.

## Recommended concurrency

**6 concurrent sub-agents.** Sweet spot.

- Below 4: under-utilized; wall-clock suffers.
- 6: each Kimi session is a separate Chrome tab; Mac Air M2 (16GB RAM) handles ~8–10 tabs before swap thrashing kicks in.
- 8: still OK, but the Kimi extension starts to throttle / drop sessions.
- Above 8: not safe. Sessions stomp each other; refs get muddled.

Hard ceiling: **8 concurrent.**

## Kimi session naming

**Use a unique session name per sub-agent per creator:** `batchNN-creatorXX`. Never share session names across sub-agents — if two sub-agents share `session="ig"`, they'll stomp each other's snapshots and get the wrong bio text.

Pattern:
```bash
# Batch 0, creator 0
SESSION="b00-c00"

# Batch 0, creator 1
SESSION="b00-c01"

# Batch 1, creator 0 (different sub-agent)
SESSION="b01-c00"
```

## Wall-clock for 90 creators

```
90 creators / 6 per sub-agent = 15 sub-agents
15 / 6 concurrent            = 3 sequential waves
3 waves × 30 min/wave        = ~90 min total
```

Reality from the fielded run: ~25 min for 7 successful batches (faster than 5 min/creator average). The pessimistic 90 min estimate is the worst case; optimistic is ~50 min.

## Token cost

```
Per sub-agent per creator:  ~2–3k input + ~1k output
Per 90-creator run:         ~150–200k tokens
Per run API cost:           ~$1–3 (Sonnet pricing)
```

70% of the tokens are bio text + bio-link page markdown. Cache hits (same bio link domain across multiple creators) cut this by ~40%.

## Sentinel pattern (CRITICAL)

Sub-agents fail silently. ~30% of dispatched sub-agents in the fielded run either crashed or never produced output. The orchestrator must detect this.

**Pattern:**

1. Each sub-agent, on completion, writes a sentinel file:
   ```json
   // tmp/email_batch_NN.done.json
   {
     "batch_id": 0,
     "started_at": "2026-07-30T10:00:00Z",
     "finished_at": "2026-07-30T10:25:00Z",
     "creators_processed": 6,
     "high_confidence_count": 2,
     "medium_confidence_count": 2,
     "low_confidence_count": 2,
     "errors": []
   }
   ```

2. Orchestrator polls for sentinels every 60s. After 15 min with no sentinel for a batch, re-dispatch.

3. Before consolidation, assert:
   ```python
   dispatched = json.load(open("tmp/dispatched.json"))["batches"]
   done = [f for f in os.listdir("tmp/") if f.endswith(".done.json")]
   missing = set(dispatched) - set(done)
   if missing:
       log.warning(f"{len(missing)} batches failed: {missing}")
       # Re-dispatch or surface to user
   ```

## Caching

To save tokens on repeat runs:

- **Kimi snapshot cache:** `(username, bio_hash, expires_at)` in `tmp/snapshot_cache.json`. TTL 30 days. Re-snapshot only on cache miss.
- **WebFetch cache:** `(url, content_hash, expires_at)` in `tmp/webfetch_cache.json`. TTL 7 days. If the same domain appears in a new batch, reuse the cached page.
- **`getent hosts` cache:** `(domain, dns_result, expires_at)` in `tmp/dns_cache.json`. TTL 24 hours.

Hit rate on a 90-creator cohort:
- Snapshot cache: ~95% hit after first run (bios rarely change in 30 days).
- WebFetch cache: ~40% hit (different creators link to same domains often).
- DNS cache: ~30% hit.

## Scaling past 500 creators

At 500+ creators, the bottleneck shifts from Kimi session-rotation to the Mac's browser RAM. Recommendations:

- Split the run across 2+ Macs (one per cohort chunk).
- Use `--cache-ttl 7d` for snapshots (more aggressive caching).
- Lower concurrency to 4 to reduce simultaneous Kimi sessions.
- Allow ~3 hours for a 500-creator run.

If scaling to 1000+ creators: re-architect to use the IG Creator API (requires a Business account) instead of Kimi Web Bridge.

## Cost optimization: skip Kimi for creators with rich bios in input CSV

If the input CSV's `bio` column already contains a literal email (regex hit), skip Step B entirely and mark confidence=HIGH. This saves ~30s per creator.

Trade-off: you lose the chance to expand a truncated bio. Acceptable when the bio is already long (>300 chars) and email regex hit in the first 200 chars.

Heuristic:
```python
def should_skip_kimi(bio_text: str) -> bool:
    if len(bio_text) > 300:
        emails = re.findall(EMAIL_RE, bio_text)
        if emails:
            return True  # rich bio + literal email → trust CSV
    return False
```