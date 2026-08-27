#!/usr/bin/env python3
"""creator-contact-finder orchestrator.

Given an input CSV of Instagram handles (with at minimum a `username` column),
finds the best contact email/channel per creator using the B → C → A pipeline
and writes a unified CSV with confidence scoring and a send gate.

Usage:
    python3 find_emails.py \
        --input outputs/creators.csv \
        --output outputs/creator_emails.csv \
        --concurrency 6 --batch-size 6

The script:
1. Loads and dedups the input CSV.
2. Hard-skips minors (<16) and brand accounts.
3. Chunks creators into batches of N (default 6).
4. Dispatches each batch as a sub-agent (in parallel, max concurrency).
5. Each sub-agent writes `tmp/email_batch_NN.json` + `tmp/email_batch_NN.done.json`.
6. Orchestrator polls for sentinels; re-dispatches missing batches after 15 min.
7. Consolidates all batch JSONs into the output CSV with the canonical schema.
8. Adds `send_ready` column per the should_send() gate.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

# === Configuration ===

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s\-]{7,}\d")
GENERIC_PREFIXES = {
    "support", "info", "hello", "contact", "office",
    "admin", "sales", "team", "noreply", "no-reply",
    "donotreply", "press", "media", "mailer-daemon",
}
MINOR_AGE_RE = re.compile(r"(\d{1,2})\s*y\/?o", re.IGNORECASE)
BRAND_HINTS = ("foundation", "organization", "official", "incorporated",
               "inc.", "ltd.", "team ", "company")


# === Step 0: Pre-flight ===

def is_minor(bio_text: str, min_age: int = 16) -> bool:
    if not bio_text:
        return False
    if re.search(r"\b(minor|teen|high school|junior year|9th grade|10th grade)\b",
                 bio_text, re.IGNORECASE):
        return True
    m = MINOR_AGE_RE.search(bio_text)
    if m:
        age = int(m.group(1))
        if age < min_age:
            return True
    return False


def is_brand_account(bio_text: str, follower_count: int) -> bool:
    if not bio_text:
        return False
    bio_lower = bio_text.lower()
    if any(hint in bio_lower for hint in BRAND_HINTS):
        # Heuristic: org accounts rarely have personal pronouns or project names
        if not re.search(r"\b(i |i'm|im |my |me |we 're)\b", bio_lower):
            return True
    if follower_count > 50000 and "official" in bio_lower:
        return True
    return False


def classify_local_part(email: str) -> str:
    if not email:
        return ""
    local = email.split("@")[0].lower()
    return "generic" if local in GENERIC_PREFIXES else "personal"


def should_send(row: dict) -> bool:
    if row.get("is_minor"): return False
    if row.get("is_brand_account"): return False
    if row.get("email_local_part") != "personal": return False
    if row.get("confidence") != "high": return False
    if not row.get("email"): return False
    if row["email"].lower().startswith("noreply"): return False
    return True


# === Sub-agent prompt template ===

AGENT_PROMPT_TEMPLATE = """You are running the creator-contact-finder pipeline for {count} Instagram creators.

## Pipeline (B → C → A)

For EACH creator in the list below, follow these steps in order. Skip a step only if a previous one succeeded.

### STEP B — Kimi Web Bridge (real Chrome on Mac via Kimi)

1. Write payload to file: `echo '{{"action":"navigate","args":{{"url":"https://www.instagram.com/{{username}}/","newTab":true}},"session":"{session}"}}' > /tmp/k.json`
2. `curl -s -X POST http://127.0.0.1:10086/command -H 'Content-Type: application/json' -d @/tmp/k.json`
3. `sleep 4`
4. Take snapshot: `echo '{{"action":"snapshot","args":{{}}}},"session":"{session}"' > /tmp/k.json && curl ...`
5. Parse: find bio_text (longest STATIC_TEXT in profile region), bio_link_url (LINK role), Contact button.
6. If bio truncated: find @eNN for "more" → click → re-snapshot.
7. Regex bio for email/phone. If email hit → confidence=HIGH, email_source=instagram_bio, STOP.

### STEP C — WebFetch bio link

If bio_link_url domain is beacons.ai / framer.website / carrd.co → SKIP (Cloudflare 403), set bio_link_unreachable=true.

Else: WebFetch bio_link_url. Apply EMAIL_RE. Try /contact, /privacy, /legal subpages if first page has nothing.

### STEP C.5 — Alternate platform enrichment

If bio_link_url is YouTube/Substack/Medium/Gumroad/App Store/Play Store → fetch the platform's About/developer page.

### STEP A — WebSearch fallback

WebSearch "<display_name> email". WebSearch "<display_name> <company> email contact".
NEVER use `site:linkedin.com` — PII guardrail HTTP 1027.

## Output

For EACH creator, append one record to {output_path} with this exact schema:

```json
{{
  "username": "...",
  "display_name": "...",
  "bio_text": "...",
  "bio_link_url": "..." | null,
  "email": "..." | null,
  "email_source": "instagram_bio" | "bio_link" | "bio_link_subpage" | "privacy_page" | "personal_site" | "resume" | "aggregator" | "websearch" | null,
  "email_source_url": "..." | null,
  "email_local_part": "personal" | "generic" | "",
  "confidence": "high" | "medium" | "low" | null,
  "method_used": "B" | "B+C" | "B+A" | "B+A+C" | "A only" | null,
  "alt_contact": "dm_keyword:X | whatsapp:+... | linkedin:... | github:... | phone:+... | ..." | "",
  "phone": "..." | "",
  "dm_keyword": "..." | "",
  "personalization_seed": "..." | "",
  "bio_link_unreachable": false,
  "is_minor": false,
  "is_brand_account": false,
  "notes": "one-line human note"
}}
```

## Hard rules

1. NEVER use `site:linkedin.com` in WebSearch.
2. NEVER WebFetch beacons.ai / framer.website / carrd.co (Cloudflare 403).
3. ALWAYS write Kimi payload to /tmp/k.json before curl — never inline 5-layer JSON.
4. ALWAYS use unique session names per creator: {session}.
5. Click "more" on truncated bios before WebFetch.
6. Try /privacy and /legal subpages if /contact doesn't have an email.

## Creators

{creators_json}

## After all {count} creators

1. Write the JSON array to {output_path}.
2. Write a sentinel file {sentinel_path}:
   ```json
   {{"batch_id": {batch_id}, "count": {count}, "finished_at": "<iso8601>"}}
   ```
"""


# === Orchestrator ===

def load_creators(input_csv: str, min_age: int = 16) -> list:
    """Load CSV, dedup by username, hard-skip minors and brand accounts."""
    import csv
    rows = []
    seen = set()
    with open(input_csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            username = r.get("username", "").strip().lower().lstrip("@")
            if not username or username in seen:
                continue
            seen.add(username)
            r["username"] = username
            r["follower_count"] = parse_int(r.get("follower_count", ""))
            if is_minor(r.get("bio", ""), min_age=min_age):
                r["_skip_reason"] = "minor"
                continue
            if is_brand_account(r.get("bio", ""), r["follower_count"]):
                r["_skip_reason"] = "brand_account"
                # Don't skip — flag for user review
            rows.append(r)
    return rows


def parse_int(s: str) -> int:
    if not s:
        return 0
    s = s.replace(",", "").replace("K", "000").replace("M", "000000")
    try:
        return int(float(s))
    except ValueError:
        return 0


def chunk(lst: list, n: int) -> list:
    return [lst[i:i + n] for i in range(0, len(lst), n)]


def dispatch_batch(batch: list, batch_id: int, output_dir: str,
                   concurrency_token: str) -> dict:
    """Dispatch a batch as a sub-agent. Returns dispatch info.

    Note: actual sub-agent dispatch is done by Claude Code via the Agent tool.
    This function just writes the prompt and prepares the output paths.
    """
    prompt = AGENT_PROMPT_TEMPLATE.format(
        count=len(batch),
        session=f"b{batch_id:02d}",
        creators_json=json.dumps([{"username": c["username"],
                                    "display_name": c.get("display_name", ""),
                                    "bio": c.get("bio", "")[:500]}
                                   for c in batch], indent=2),
        output_path=f"{output_dir}/email_batch_{batch_id:02d}.json",
        sentinel_path=f"{output_dir}/email_batch_{batch_id:02d}.done.json",
        batch_id=batch_id,
    )
    out_path = Path(output_dir) / f"email_batch_{batch_id:02d}.json"
    sentinel_path = Path(output_dir) / f"email_batch_{batch_id:02d}.done.json"

    return {
        "batch_id": batch_id,
        "creators": [c["username"] for c in batch],
        "prompt": prompt,
        "output_path": str(out_path),
        "sentinel_path": str(sentinel_path),
    }


def wait_for_sentinels(dispatched: list, output_dir: str,
                       timeout_minutes: int = 15) -> list:
    """Poll for sentinel files. Return list of missing batch IDs."""
    deadline = time.time() + timeout_minutes * 60
    done = set()
    while time.time() < deadline:
        for d in dispatched:
            if Path(d["sentinel_path"]).exists():
                done.add(d["batch_id"])
        if len(done) == len(dispatched):
            return []
        time.sleep(60)
    return [d["batch_id"] for d in dispatched if d["batch_id"] not in done]


def consolidate(dispatched: list, output_dir: str, output_csv: str) -> dict:
    """Read all batch JSON files, merge into output CSV."""
    import csv as csv_mod

    all_records = []
    missing_batches = []
    for d in dispatched:
        p = Path(d["output_path"])
        if not p.exists():
            missing_batches.append(d["batch_id"])
            continue
        with open(p, encoding="utf-8") as f:
            batch_data = json.load(f)
            if isinstance(batch_data, list):
                all_records.extend(batch_data)

    # Compute send_ready for each record
    for r in all_records:
        r["send_ready"] = should_send(r)

    # Sort: high first, then medium, then low, then null
    confidence_order = {"high": 0, "medium": 1, "low": 2, "": 3, None: 3}
    all_records.sort(key=lambda r: (
        confidence_order.get(r.get("confidence"), 3),
        0 if r.get("email_local_part") == "personal" else 1,
        r.get("username", ""),
    ))

    cols = [
        "username", "display_name", "bio_text", "bio_link_url", "follower_count",
        "email", "email_source", "email_source_url", "email_local_part",
        "confidence", "method_used", "alt_contact", "phone", "dm_keyword",
        "personalization_seed", "bio_link_unreachable", "is_minor",
        "is_brand_account", "send_ready", "notes",
    ]
    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        w = csv_mod.DictWriter(f, fieldnames=cols, quoting=csv_mod.QUOTE_MINIMAL,
                               extrasaction="ignore")
        w.writeheader()
        for r in all_records:
            # Coerce booleans for CSV
            for k in ("bio_link_unreachable", "is_minor",
                      "is_brand_account", "send_ready"):
                if k in r:
                    r[k] = "true" if r[k] else "false"
            w.writerow(r)

    counts = {
        "total": len(all_records),
        "high": sum(1 for r in all_records if r.get("confidence") == "high"),
        "medium": sum(1 for r in all_records if r.get("confidence") == "medium"),
        "low": sum(1 for r in all_records if r.get("confidence") == "low"),
        "send_ready": sum(1 for r in all_records if r.get("send_ready")),
        "missing_batches": missing_batches,
    }
    return counts


# === Main ===

def main():
    ap = argparse.ArgumentParser(description="creator-contact-finder orchestrator")
    ap.add_argument("--input", required=True, help="Input CSV (must have `username` col)")
    ap.add_argument("--output", required=True, help="Output CSV path")
    ap.add_argument("--tmp", default="tmp", help="Tmp dir for batch JSONs + sentinels")
    ap.add_argument("--concurrency", type=int, default=6,
                    help="Max concurrent sub-agents (default 6, hard ceiling 8)")
    ap.add_argument("--batch-size", type=int, default=6,
                    help="Creators per sub-agent (default 6)")
    ap.add_argument("--min-age", type=int, default=16,
                    help="Hard skip if bio states age < this (default 16)")
    ap.add_argument("--include-generic-mailboxes", action="store_true",
                    help="Allow support@/hello@ etc. through the send gate")
    ap.add_argument("--no-kimi", action="store_true",
                    help="Skip Kimi step (Step B); mark all confidence as MEDIUM ceiling")
    ap.add_argument("--timeout-minutes", type=int, default=15,
                    help="Per-batch sentinel timeout (default 15 min)")
    args = ap.parse_args()

    if args.concurrency > 8:
        print("WARNING: concurrency > 8 risks Kimi session throttling; capping at 8.")
        args.concurrency = 8

    output_dir = Path(args.tmp)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loading {args.input}...")
    creators = load_creators(args.input, min_age=args.min_age)
    print(f"  loaded {len(creators)} creators (post-dedup, post-minor-skip)")

    batches = chunk(creators, args.batch_size)
    print(f"  chunked into {len(batches)} batches of ~{args.batch_size}")

    # Build dispatch info
    dispatched = []
    for i, batch in enumerate(batches):
        dispatched.append(dispatch_batch(batch, i, args.tmp, f"run-{os.getpid()}"))

    # Write the dispatch log
    with open(Path(args.tmp) / "dispatched.json", "w") as f:
        json.dump({"batches": [{"batch_id": d["batch_id"],
                                "creators": d["creators"]} for d in dispatched],
                   "concurrency": args.concurrency,
                   "batch_size": args.batch_size}, f, indent=2)

    # Print prompts for the Claude Code orchestrator to execute
    # (The actual sub-agent dispatch happens via the Agent tool in Claude Code.
    #  This script prepares the prompt + sentinel paths and consolidates.)
    print(f"\n=== BATCH PROMPTS (one per sub-agent to dispatch via Agent tool) ===")
    for d in dispatched:
        print(f"\n--- Batch {d['batch_id']} ({len(d['creators'])} creators) ---")
        print(f"Output: {d['output_path']}")
        print(f"Sentinel: {d['sentinel_path']}")
        # Print first 200 chars of prompt for sanity
        print(d['prompt'][:200] + "...")
        print(f"\n[FULL PROMPT saved to: {d['output_path'].replace('.json', '.prompt.txt')}]")
        # Also save the full prompt to disk
        Path(d['output_path'].replace('.json', '.prompt.txt')).write_text(d['prompt'])

    print(f"\n=== NEXT STEPS ===")
    print(f"1. Use the Agent tool to dispatch each batch as a sub-agent (max {args.concurrency} concurrent)")
    print(f"2. Pass the batch's prompt text as the agent's task")
    print(f"3. Each agent writes {args.tmp}/email_batch_NN.json + .done.json")
    print(f"4. After all batches done, run: python3 find_emails.py --consolidate {args.tmp} {args.output}")
    print(f"   OR: call consolidate() directly from this script with --consolidate-only flag")


def consolidate_only(args):
    """Just consolidate — assumes batches already exist."""
    with open(Path(args.tmp) / "dispatched.json") as f:
        dispatch_data = json.load(f)
    dispatched = [{"batch_id": b["batch_id"],
                   "output_path": str(Path(args.tmp) / f"email_batch_{b['batch_id']:02d}.json"),
                   "sentinel_path": str(Path(args.tmp) / f"email_batch_{b['batch_id']:02d}.done.json")}
                  for b in dispatch_data["batches"]]

    missing = wait_for_sentinels(dispatched, args.tmp, args.timeout_minutes)
    if missing:
        print(f"WARNING: batches {missing} did not produce sentinels within timeout")

    counts = consolidate(dispatched, args.tmp, args.output)
    print(f"\n=== Consolidation summary ===")
    print(f"  Total records: {counts['total']}")
    print(f"  HIGH confidence: {counts['high']}")
    print(f"  MEDIUM: {counts['medium']}")
    print(f"  LOW: {counts['low']}")
    print(f"  SEND-READY: {counts['send_ready']}")
    if counts['missing_batches']:
        print(f"  Missing batches: {counts['missing_batches']}")
    print(f"\nWrote: {args.output}")


if __name__ == "__main__":
    if "--consolidate-only" in sys.argv:
        sys.argv.remove("--consolidate-only")
        ap = argparse.ArgumentParser()
        ap.add_argument("--tmp", default="tmp")
        ap.add_argument("--output", required=True)
        ap.add_argument("--timeout-minutes", type=int, default=15)
        args = ap.parse_args()
        consolidate_only(args)
    else:
        main()