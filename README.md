# Creator Contact Finder

A [Claude Code](https://claude.com/claude-code) skill that enriches a list of Instagram handles with verified contact info — email (confidence-scored), WhatsApp, DM keyword, phone, LinkedIn, or GitHub — for outreach, ambassador programs, or influencer campaigns.

## What problem does this solve?

Instagram deliberately makes contact info hard to scrape: bios are truncated behind a "more" click, emails aren't in any API response a logged-out client can reach, and most creators below a few thousand followers are too small to be search-indexed at all. Single-method approaches (just WebSearch, or just fetching the bio link) each fail on a large share of any real cohort.

This skill combines three methods in sequence — real-browser bio reading, bio-link scraping (with subpage enrichment), and search fallback — because each step recovers what the previous one missed. It also builds in the compliance and hygiene rules that matter once you're about to actually email people: minors are hard-skipped, generic mailboxes (`support@`, `hello@`) are excluded from the auto-send gate, and every claim traces back to where it was actually found.

## How it works

```
STEP 0   Pre-flight: dedup by username, hard-skip minors (<16) and brand accounts
STEP B   Real browser reads the live IG bio + bio link (click "more" if truncated)
STEP C   Fetch the bio link; regex for mailto/email/phone; try /contact, /privacy,
         /legal subpages; alternate-platform enrichment (YouTube About, Substack,
         Gumroad, Play Store, App Store)
STEP A   Search fallback: "<name> email", "<name> <company> email"
```

Each step authenticates the next: B gets the *current* bio link (not a stale one from an old CSV), C fetches the real destination and scans it, A patches whatever gaps remain. In testing, the combined pipeline beat every single-method baseline by a wide margin.

## Confidence scoring + send gate

| Confidence | Trigger |
|---|---|
| HIGH | email in IG bio, literal `mailto:` on the fetched page, email repeated ≥3×, or a resume/portfolio lists it explicitly |
| MEDIUM | generic mailbox at a founder-owned domain, single-source personal-style email, unverified search snippet |
| LOW | inferred / one weak signal |
| *(none)* | no email found |

**The send gate is opt-out, not opt-in.** A row is only marked `send_ready` if confidence is HIGH, the mailbox is personal (not `support@`/`hello@`/etc.), the account isn't flagged as a minor, and it isn't a brand account. Everything else is surfaced in the output CSV for human review — never auto-sent.

## Compliance built in, not bolted on

- **Minors are hard-skipped.** Any bio matching an age-under-16 pattern (or explicit "minor/teen/school" language) is excluded from email outreach entirely — this is a hard rule, not a confidence downgrade.
- **Generic mailboxes are blocked by default.** `support@`, `info@`, `hello@`, `contact@`, etc. require an explicit override flag to include in a send batch.
- **GDPR-aware sourcing.** Emails found on a `/privacy` or `/legal` page are treated as high-confidence specifically because those jurisdictions require a real, monitored inbox there.
- **No PII in logs.** Only the email + source URL should be logged — never the full fetched page body containing it.

## Requirements

- A way to drive a real, already-logged-into-Instagram browser session (Step B needs this — logged-out scraping cannot read Instagram bios at any real scale). This skill was built against a browser-automation bridge; adapt Step B to whatever equivalent you have.
- Web search and web-fetch tool access for Steps A and C.
- Python 3 for the orchestrator script (`scripts/find_emails.py`).

## Quick start

```bash
python3 scripts/find_emails.py \
  --input outputs/creators.csv \
  --output outputs/creator_emails.csv \
  --concurrency 6 --batch-size 6
```

Input: a CSV with at least a `username` column. Output: a CSV following the schema in `references/output_schema.md`, plus a `dispatched.json` log for crash recovery.

## Repo structure

```
SKILL.md                      Entry point — pipeline overview, hard rules, quick start
references/
  methodology.md              The full B -> C -> A pipeline spec, with why each step matters
  edge_cases.md                20 documented edge cases (Cloudflare walls, DM-only funnels,
                               minors, aggregator bio links, multi-email conflicts, etc.)
  anti-patterns.md            20 things that looked reasonable but caused real failures,
                               each with what to do instead
  output_schema.md            Exact CSV column types, confidence-scoring logic, sample rows
  parallelization.md          Batch size, concurrency limits, caching, and cost numbers
scripts/
  find_emails.py               Orchestrator: dispatch, sentinel-based crash recovery, consolidation
```

## A note on the examples in `references/`

The reference docs illustrate real edge cases hit during actual runs. All names, handles, emails, and companies used as examples have been replaced with fictional stand-ins — the lesson from each case is preserved, but no real person's contact information is included.

## Limitations

- Depends on a working real-browser automation path for Step B — without it, hit rate drops substantially (Instagram bios are effectively unreachable logged-out).
- Bio-link scraping (Step C) is blocked by Cloudflare on some link-in-bio platforms (beacons.ai, framer) — the skill detects and works around this, but can't force through it.
- Search fallback (Step A) explicitly avoids `site:linkedin.com` queries, which trigger a PII guardrail — LinkedIn enrichment is intentionally limited as a result.
