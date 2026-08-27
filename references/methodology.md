# Methodology — B → C → A Pipeline

The full pipeline that beat every single-method baseline in the test phase (3 creators × 3 methods, 48.6% hit rate at scale, 9 HIGH-confidence sends out of 35 creators fielded).

## Test phase — what was tried

| Method | Tool(s) | Yield (3 creators) | What it actually gave |
|---|---|---|---|
| **A** WebSearch + WebFetch only | `WebSearch`, `WebFetch` | 1/3 | LinkedIn snippets sometimes contain plain-text emails. Misses IG-internal links entirely. |
| **B** Kimi Web Bridge (real Chrome) | terminal/exec → Kimi `navigate`/`snapshot`/`click` | 0/3 emails, but **3/3 accurate bio + bio link** | Truncated bios expand via "more" click. Bio link is the canonical URL. |
| **C** Personal site / bio link scraping | `WebFetch` on bio link + regex | 1/3 (highest confidence) | When the bio link resolves and has a `mailto:`, this is gold. |

**Single methods all fail.** A alone misses bios entirely (Google indexes IG thinly); B alone never finds email inline (IG hides it); C alone fails when the URL is wrong, dead, or Cloudflare-walled.

**Combined B → C → A wins** because each step authenticates the next:
- B authenticates the bio (gets the *current* bio link, not the stale one in the CSV).
- C fetches the actual destination and regex-scans for mailto/email.
- A patches gaps when C fails.

## Full pipeline spec

### STEP 0 — Pre-flight

```
For each row in input CSV:
  - normalize username (lowercase, strip '@')
  - dedup by username (case-insensitive); if duplicate, keep row with most non-empty fields
  - HARD SKIP if bio_text matches minor patterns:
        (\d{1,2})\s*y\/?o with parsed age < 16
        | /\bminor\b/i
        | /\bteen\b/i
        | /\bhigh school\b/i
        | /\bjunior year\b/i
  - HARD SKIP if is_brand_account(bio_text, follower_count):
        follower_count > 50000 + bio says "Foundation/Organization/Company/Official"
        OR bio lists no personal pronouns, no project name, just an org tagline
```

### STEP B — Kimi Web Bridge

Tool: real Chrome on user's Mac via Kimi Web Bridge (port 10086).

```
# Write payload to file (NEVER inline JSON in 5-layer bash strings)
B.1  echo '{"action":"navigate","args":{"url":"https://www.instagram.com/<username>/","newTab":true},"session":"batchNN-creatorXX"}' > /tmp/k.json
     curl -s -X POST http://127.0.0.1:10086/command -H 'Content-Type: application/json' -d @/tmp/k.json
     sleep 4   # let IG render

B.2  echo '{"action":"snapshot","args":{}},"session":"batchNN-creatorXX"' > /tmp/k.json
     curl ...   → /tmp/snap.json
     Parse: find STATIC_TEXT/TEXT in profile region for bio_text (longest wins)
     Find LINK role node with name=URL → bio_link_url
     Check for button named "Contact" / "Email" (business account indicator)

B.3  If bio looks truncated (length < 200 chars OR contains '…more' element):
       find @eNN for the "more" element → click → re-snapshot → re-parse bio_text

B.4  Regex bio_text:
       EMAIL_RE = [A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}
       PHONE_RE = (\+?\d[\d\s\-]{7,}\d)
       If EMAIL_RE hits → confidence=HIGH, email_source=instagram_bio, STOP
       If PHONE_RE hits → record in alt_contact as whatsapp: or phone:
```

**Critical:** if Step B fails or Kimi is offline, mark the run as `--no-kimi` mode and skip to Step A with confidence=MEDIUM ceiling.

### STEP C — WebFetch the bio link

```
C.1  If bio_link_url domain in {beacons.ai, framer.website, framer.ai, carrd.co}:
       SKIP WebFetch (Cloudflare 403).
       Set bio_link_unreachable=true.
       Jump to C.5 (alternate platform enrichment) and then Step A.

C.2  WebFetch bio_link_url with prompt:
       "Extract every email, mailto, phone, and physical address on this page.
        Return as a JSON list of {type, value, context}."
     Apply EMAIL_RE + PHONE_RE to returned markdown.
     If literal mailto: in HTML → confidence=HIGH, email_source=bio_link
     If email in plain text on first page → confidence=HIGH

C.3  Try subpages in this order (each is a separate WebFetch):
       /contact, /contact-us, /about, /imprint, /legal, /privacy, /team, /colophon
     A real monitored inbox MUST appear on /privacy or /legal (GDPR/CCPA).
     If hit → email_source=privacy_page or bio_link_subpage, confidence=HIGH

C.4  Cache bio-link page markdown globally by URL.
     If same domain appears in another batch, skip C.2 and reuse the cached page.

C.5  Alternate-platform enrichment (in parallel where possible):
       play.google.com/store/apps/details?id=...
         → fetch listing → look for "Contact developer" link → WebFetch that
       apps.apple.com/...
         → fetch listing → look for "Developer Website" → WebFetch that
       youtube.com/@<handle>
         → fetch youtube.com/@<handle>/about → look for "Business inquiries: ..."
       substack.com
         → fetch the creator's profile page → footer often has email
       gumroad.com/<creator>
         → fetch creator's page → "About" or footer
       medium.com/@<handle>
         → fetch footer → often has email or "Subscribe to ..."
       stan.store / linktr.ee / about.me / lnk.bio / cms.visionbio.io
         → fetch aggregator → recursively apply C.2 to each listed channel

C.6  If email still not found → mark bio_link_no_email=true, set email=null, proceed to Step A.
```

### STEP A — WebSearch fallback

```
A.1  WebSearch "<display_name> email"
A.2  WebSearch "<display_name> <company_from_bio> email contact"
A.3  WebSearch "<display_name> founder <company>"
A.4  WebSearch "<username> instagram contact"
A.5  *** NEVER USE `site:linkedin.com` — PII guardrail HTTP 1027 ***

For each search hit that looks like a personal site:
  → WebFetch that page → re-apply C.2 logic

For resume / portfolio / ArtStation hits:
  → confidence=HIGH if page has literal email
  → confidence=MEDIUM if only inferred from context

If still no email:
  → confidence=LOW, method=A only
  → alt_contact = "dm_keyword: ..." or "IG DM @<handle>"
```

## Why each step matters (concrete wins from the fielded run)

| Step | What it caught that nothing else would |
|---|---|
| B.3 click "more" | `@jordanmillstudio` truncated bio → "Business: jordanmillstudio@gmail.com" revealed |
| C.2 bio_link | `@marcusk.d` → marcusk.dev had mailto + 3× mention → HIGH |
| C.3 /privacy | `@ninafel.io` → trackyapp.life/privacy → nina@trackyapp.life → HIGH (GDPR-mandated) |
| C.5 alt-platform | `@rohanv_` → artstation.com/resume → rohanv2024@gmail.com → HIGH |
| B.4 bio scan | 5 creators with literal gmail in bio: dereklim.creates, priyanka.designs, mr__filmwork__22, itstomdark, samuelrei_vfx — all HIGH-confidence sends |
| A.2 founder search | `@kabirmehta_` → driftlab.studio domain → hello@driftlab.studio → HIGH |
| A.4 IG contact search | `@ashwina_` → ashwinanand.tech → mailto → HIGH |

## What failed

These are the cases where even B → C → A returns null. The skill records them with `confidence=null, email=null, alt_contact=IG DM` and lets the user decide whether to escalate to DM outreach (`instagram-ai-manager`).

- Personal account with no bio link at all and bio truncated to single emoji (rare)
- Bio links to a Notion page that's public-but-gated (JS-rendered)
- Bio links to a Facebook page behind login wall
- Bio says "DM 'X' for collab" — explicitly funneling to IG DM, not email

## Cost & scaling notes

- 6 creators per sub-agent × 6 concurrent = 36 per wave. Sweet spot — beyond 8 concurrent, Kimi sessions throttle.
- Each creator takes 3–10 min wall-clock (slow case is Kimi stalls on IG load).
- ~150–200k tokens per 90-creator run (~$1–3 API cost).
- Caching bio-link page markdown by domain saves ~40% of WebFetch calls on repeat runs.
- 30-day TTL on Kimi snapshots saves ~70% of Kimi calls on repeat runs (creator bios rarely change).