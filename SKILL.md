---
name: creator-contact-finder
description: >
  Find verified contact info for Instagram creators, founders, and influencers
  at scale. Given a CSV (or list) of Instagram handles, discovers the BEST
  contact channel per creator — email (with HIGH/MEDIUM/LOW confidence scoring
  and a send gate that auto-excludes generic mailboxes like support@/hello@),
  WhatsApp, DM keyword, phone, LinkedIn, or GitHub. Uses a three-stage
  pipeline (B → C → A) that combines real-browser Chrome via Kimi Web Bridge,
  WebFetch on the bio link (with subpage enrichment), and WebSearch fallback.
  Handles Cloudflare-walled bio links (beacons.ai, framer), NXDOMAIN domains,
  DM-only funnels, minors (auto-skipped), brand accounts, and YouTube/Substack/
  Gumroad/App-Store alternate-platform enrichment. Use this whenever the user
  wants to build an outreach list from an Instagram cohort, enrich a creator
  CSV with contact info, generate cold-email lists from social profiles, or
  find verified emails for a list of influencers. Trigger phrases: "find
  emails for these creators", "enrich this IG list", "creator outreach",
  "build-in-public creator list", "ambassador contact info", "extract emails
  from Instagram", "/find-emails", "contact info for these influencers".
---

# creator-contact-finder

Enrich a creator CSV with verified contact channels. The pipeline beats any single method by combining real-browser reading (Kimi), bio-link scraping (WebFetch), and search fallback (WebSearch) with strict confidence gating.

## When to use

- User has a CSV/list of Instagram handles and wants emails / contact info for outreach
- "find emails for these creators"
- "enrich this cohort", "ambassador list", "outreach list"
- "contact info for these influencers"

Do **not** use for: cold-DM outreach automation (use `instagram-ai-manager`), LinkedIn-only enrichment, or scraping a single creator's site (read the page directly).

## Inputs

CSV with at least a `username` column. Optional: `display_name`, `bio` (treated as fallback hint only — re-read live), `follower_count`, `post_caption` (use for personalization seeds).

Example minimal input:

```csv
username
jordanmillstudio
marcusk.d
rohanv_
```

## Outputs

CSV with the schema in `references/output_schema.md`. Key columns:
`email`, `email_source`, `email_source_url`, `email_local_part` (personal|generic),
`confidence` (high|medium|low|null), `method_used`, `alt_contact`,
`is_minor`, `bio_link_unreachable`, `notes`.

## Quick start

```bash
# 1. Make sure Kimi Web Bridge is up on the Mac (port 10086) — see kimi-web-bridge skill
# 2. Run the orchestrator
python3 ~/.claude/skills/creator-contact-finder/scripts/find_emails.py \
  --input outputs/creators.csv \
  --output outputs/creator_emails.csv \
  --concurrency 6 --batch-size 6
```

The orchestrator handles dispatch, sub-agent prompts, sentinel files for crash recovery, and the send gate (`should_send`). It outputs `creator_emails.csv` plus a `dispatched.json` log.

## Pipeline at a glance

```
STEP 0  Pre-flight: dedup by username, hard-skip minors (<16) and brand accounts
STEP B  Kimi Web Bridge → real Chrome reads live IG bio + bio link. Click "more" if truncated.
STEP C  WebFetch the bio link → regex for mailto/email/phone; try /contact, /privacy, /legal subpages; alt-platform enrichment (YT About, Substack, Gumroad, Play Store, App Store)
STEP A  WebSearch fallback → "<name> email"; "<name> <company> email". NEVER `site:linkedin.com` (PII guardrail).
```

Why this beats any single method: B alone yields 0 emails (IG hides them); C alone fails on Cloudflare and NXDOMAIN; A alone misses 70% of bios because Google's index of IG is thin.

For full pipeline detail: `references/methodology.md`.

## Confidence scoring + send gate

| Confidence | Trigger |
|---|---|
| HIGH | email in IG bio (truncated or not), literal `mailto:` on fetched page, email repeated ≥3×, or resume/portfolio lists email explicitly |
| MEDIUM | generic mailbox (support/info/hello/contact) at founder-owned domain, single-source mention of personal-style gmail, WebSearch snippet not re-verified |
| LOW | inferred / one weak signal |
| null | no email found |

**Send gate** (`should_send`): `confidence == "high"` AND `email_local_part == "personal"` AND `not is_minor` AND `not is_brand_account`. Everything else is surfaced in the CSV but **never auto-sent**.

Email-local-part classifier:

| Local-part | Classification |
|---|---|
| `support`, `info`, `hello`, `contact`, `office`, `admin`, `sales`, `team`, `noreply`, `press`, `media` | **generic** (block) |
| anything else (incl. first-name + surname, founder-name gmail) | **personal** (allow) |

## Hard rules

These are *non-negotiable*. Violating any of them wastes calls or causes compliance issues:

1. **Never trust the input CSV's `bio` field without re-reading via Kimi.** Bios are truncated, HTML-escaped, and outdated.
2. **Never use `WebSearch "<name> site:linkedin.com"`** — triggers PII guardrail (HTTP 1027). Drop the `site:` operator.
3. **Never WebFetch `beacons.ai/*`, `framer.website/*`, `carrd.co/*`** — Cloudflare 403. WebSearch for the cached version, or use Kimi.
4. **Never send to a generic mailbox (`support@`, `hello@`, etc.)** without explicit user override.
5. **Never include minors** (bio states age <16) in email outreach. Compliance: GDPR-K, COPPA, CAN-SPAM, FTC.
6. **Always click "more" on a truncated IG bio** before any other step. Verified accounts especially put the email after the cut.
7. **Always write the inner Kimi payload to a temp file** (`echo '{...}' > /tmp/k.json && curl -d @/tmp/k.json`). Five-layer JSON escaping is a bug factory.
8. **Always wait for a `done.json` sentinel** before dispatching the next batch. Silent failures are the #1 cause of missing data.
9. **Always try `/privacy` and `/legal` subpages** when the homepage has no email — GDPR forces a real monitored inbox.
10. **Always dedup by username (lowercase)** and keep the row with the most non-empty fields.

Full anti-pattern list with explanations: `references/anti-patterns.md`.

## Edge cases (top 10 — full list in references/edge_cases.md)

| Case | Detection | Handling |
|---|---|---|
| Cloudflare 403 (beacons.ai, framer.website) | WebFetch 403 / "Just a moment..." | Skip WebFetch; WebSearch cached version; mark `bio_link_unreachable=true` |
| NXDOMAIN / parked domain | DNS fail or "for sale" page | Mark unreachable; search for company name elsewhere |
| Business account Contact button | Kimi snapshot has button "Contact"/"Email" | Click it; capture email; confidence=HIGH |
| DM-only funnel ("DM 'X' = …") | bio regex `/DM ["']([^"']+)["']/i` | Record `dm_keyword`; skip email; route to `instagram-ai-manager` |
| Handle-only bio link (`@marcusk.d` → `@devstudioxyz`) | bio LINK node starts with `@` | Treat handle as company; search `<handle>.com/.app/.io/.co/.studio/.life` |
| Minors (<16) | bio regex `(\d{1,2})\s*y\/?o` + parse age | **Hard skip** |
| Verified truncated bio | blue-check + bio ends at ~80 chars | Always click "more" first |
| WhatsApp-only creator | phone regex + "WhatsApp" label | Capture `whatsapp:+<intl>` in `alt_contact`; manual send |
| Platform bio link (YT, Substack, Gumroad, App Store) | bio_link domain match | Fetch `<url>/about` or developer page; often has email |
| Aggregator bio link (linktr.ee, about.me, lnk.bio, beacons.ai) | domain match | Fetch aggregator → recursively apply Step C to each listed channel |

## Parallelization

- **6 creators per sub-agent, 6 concurrent sub-agents = 36 creators per wave.** Hard ceiling 8 concurrent (Kimi session throttling beyond that).
- **Kimi session naming:** `batchNN-creatorXX` per sub-agent per creator — never share session names across sub-agents.
- **Wall-clock for 90 creators:** ~90 min (3 waves × 30 min/wave).
- **Token cost:** ~150–200k tokens per 90-creator run (~$1–3).
- **Sentinel pattern:** each sub-agent writes `tmp/email_batch_NN.done.json`; orchestrator asserts `len(done) == len(batches)` before consolidation.

Full cost rationale: `references/parallelization.md`.

## What the orchestrator script does

`scripts/find_emails.py`:

1. Load CSV → dedup by username → hard-skip minors/brand accounts → chunk into batches of 6.
2. Dispatch each batch as a sub-agent with a self-contained prompt (pipeline rules + the 6 creators + write to `tmp/email_batch_NN.json` + write sentinel `tmp/email_batch_NN.done.json`).
3. After dispatch, poll for sentinels; re-dispatch any that don't appear within 15 min.
4. Once all sentinels in, call `consolidate()` which:
   - Reads all `tmp/email_batch_NN.json` (skips missing ones, marks in notes).
   - Merges into `creator_emails.csv` sorted by confidence then local-part.
   - Adds `send_ready` column (HIGH + personal + non-minor + non-brand).
   - Prints summary: counts by confidence, count send-ready.

Sub-agent prompt template lives in `scripts/agent_prompt.txt` (auto-generated on first run if missing).

## Reference files (load on demand)

| File | When to read |
|---|---|
| `references/methodology.md` | You want the full B → C → A pipeline spec with the test-phase history |
| `references/output_schema.md` | You need the exact column types, sample rows, or send-gate logic |
| `references/anti-patterns.md` | You're about to start a run and want a checklist of things to avoid |
| `references/edge_cases.md` | You hit a creator that doesn't fit the happy path |
| `references/parallelization.md` | You're scaling past 100 creators or tuning batch size / concurrency |

## Related skills

- `kimi-web-bridge` — required for Step B (real Chrome control)
- `capy-bridge` — required for sending Kimi commands via the Mac relay
- `instagram-ai-manager` — for DM follow-ups when `dm_keyword` is set
- `gws` — for sending emails once the CSV is generated (Step 5 of an outreach campaign)