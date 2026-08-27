# Anti-Patterns — Things to Avoid

Every one of these was hit at least once in the fielded run. Each entry: **what it looks like → why it's bad → what to do instead**.

---

## 1. Trusting the user brief's URL field without re-reading the bio

**Looks like:** the input CSV has `bio_link_url` for a creator; you skip Step B and go straight to WebFetch.

**Why bad:** IG bios rotate links constantly. The CSV's bio link is often 2-4 weeks stale. `beacons.ai/<handle>` URLs from briefs are especially stale — creators switch them monthly.

**Do instead:** always run Step B first. The live bio link is canonical; the CSV is a hint only.

---

## 2. Treating WebSearch as the primary method

**Looks like:** running `WebSearch "<name> email"` first and stopping if it returns.

**Why bad:** Google's index of Instagram profiles is thin. ~80% of bio links are not in any search result. You'll get a few LinkedIn snippets and miss most creators entirely.

**Do instead:** WebSearch is Step A (fallback), not Step 0. Step B (Kimi) comes first.

---

## 3. WebFetch on beacons.ai / framer.website / carrd.co

**Looks like:** `WebFetch("https://beacons.ai/creator")`.

**Why bad:** Cloudflare blocks every bot UA with HTTP 403 + "Just a moment..." interstitial. The URL is unattainable without a real browser session with proper TLS fingerprint.

**Do instead:** check the URL domain first. If it's `beacons.ai/*`, `framer.website/*`, `framer.ai/*`, `carrd.co/*`, `carrd.me/*` — skip WebFetch. WebSearch for the *cached* version (`"creator name" site:beacons.ai`) — Google caches the rendered text. Or use Kimi to render the page (logged-in Chrome gets past Cloudflare sometimes; unreliable).

---

## 4. WebSearch with `site:linkedin.com`

**Looks like:** `WebSearch("Ashwin Anand YC site:linkedin.com")`.

**Why bad:** triggers the search backend's PII guardrail (HTTP 1027). Returns a refusal stub instead of results. Wastes ~5s per call. Affects 2-3% of all WebSearch calls in a typical run.

**Do instead:** drop the `site:` operator. `WebSearch("Ashwin Anand YC linkedin")` works occasionally. If the user is logged in to LinkedIn in Chrome, use Kimi to fetch the LinkedIn profile page directly. Otherwise, skip LinkedIn as a source entirely.

---

## 5. Sending to generic mailboxes (support@, hello@, info@)

**Looks like:** `send_email(to="hello@thrivewear.app", ...)`.

**Why bad:** these are team aliases. The founder may never see the message. Response rate is ~3-8% vs ~25-40% for personal mailboxes. Spam risk: you'll spam the wrong person repeatedly across campaigns.

**Do instead:** classify email local-part. Personal = first-name pattern, founder-name gmail, or domain with founder's name. Generic = `support|info|hello|contact|office|admin|sales|team|noreply|press|media`. Confidence downgrades to MEDIUM for generic; send gate blocks by default. User can override per-cohort with `--include-generic-mailboxes`.

---

## 6. Clicking on refs without re-snapshotting

**Looks like:** clicking `@e47`, then immediately trying to click `@e52`.

**Why bad:** IG mutates the DOM after clicks. Refs (`@eNN`) shift. You click the wrong element.

**Do instead:** re-snapshot after every click. Refs are per-snapshot; treat them as ephemeral.

---

## 7. Five-layer JSON escaping in bridge commands

**Looks like:**

```bash
curl -s -X POST -H "Authorization: Bearer $CAPY_SECRET" -H "Content-Type: application/json" \
  -d "{\"userId\":\"$CAPY_USER_ID\",\"bridgeId\":\"X\",\"command\":\"terminal/exec\",\"payload\":{\"command\":\"curl -X POST http://127.0.0.1:10086/command -d '{\\\"action\\\":...}'\",\"timeout\":20}}" \
  "$CAPY_BASE_URL/api/bridge/command"
```

Five layers: HappyCapy outer → bridge payload → Kimi payload → inner curl quotes → bash. One missed escape and you get `Bad escaped character in JSON`. ~5–10 min debugging per failure.

**Do instead:** always write the inner Kimi payload to a temp file first:

```bash
echo '{"action":"navigate","args":{"url":"...","newTab":true},"session":"..."}' > /tmp/k.json
curl -s -X POST http://127.0.0.1:10086/command -H 'Content-Type: application/json' -d @/tmp/k.json
```

Reduces escape layers from 5 to 2. This is documented in `kimi-web-bridge/SKILL.md` Troubleshooting — follow it religiously.

---

## 8. Dispatching N+1 sub-agents without verifying each one's output file

**Looks like:** spawning 11 sub-agents, then trying to consolidate — only 7 files exist.

**Why bad:** sub-agents fail silently sometimes (token limit, Kimi session timeout, crash). You don't notice until merge time, then ~30% of your data is missing.

**Do instead:** have each sub-agent write a sentinel file when finished: `tmp/email_batch_NN.done.json`. Orchestrator polls for sentinels. Any missing after 15 min gets re-dispatched. Assertion `len(done) == len(batches)` before declaring the run complete.

---

## 9. Hard-coding URLs from the brief without DNS check

**Looks like:** `WebFetch("https://timetracte.fr/contact")` — typo in the brief, doesn't resolve.

**Why bad:** ~5 min wasted per dead URL. Briefs from a month ago have stale URLs (esp. for founders who rotate domains).

**Do instead:** for every bio link, do `getent hosts <domain>` (1-line DNS check) before WebFetch. NXDOMAIN → mark `bio_link_unreachable=true`, skip to Step A.

---

## 10. `gws +send` instead of `gws gmail +send`

**Looks like:** invoking `~/.cargo/bin/gws +send --to X --subject Y`.

**Why bad:** wrong subcommand. Returns "Unknown service '+send'" immediately. Wastes a Mac-Pro round trip (~30s) per failure.

**Do instead:** the verified command is `~/.cargo/bin/gws gmail +send --to X --subject Y --body Z`. Bake this into the `gws` skill's outreach scripts; reference it instead of inlining.

---

## 11. Including minors in cold outreach

**Looks like:** `bryski: "14 y/o learning AI development | Sharing what I build + what I learn"` — bio says 14.

**Why bad:** compliance. GDPR-K (under-16), COPPA (under-13), CAN-SPAM (any age but needs verifiable parental consent), FTC Endorsement Guides. Also: just don't email kids.

**Do instead:** hard-filter. Regex `(\d{1,2})\s*y\/?o` with parsed age < 16 → skip. Plus any explicit "minor/teen/school/high-school/junior-year" mentions. Default age cutoff is 16; user can override to 18 via `--min-age` flag.

---

## 12. Sending the same email body to all recipients

**Looks like:** 9 emails, same template, only `{specific}` varies — and `{specific}` is just the bio tagline.

**Why bad:** founders get 50+ identical outreach emails per week. They recognize it instantly. Reply rate ~3% vs ~15% for a 1-sentence specific hook.

**Do instead:** the `specific` field should reference at least one specific recent post, project update, or funding round — not the bio tagline. If the input CSV has `post_caption`, use that. If not, WebFetch the creator's latest post via Kimi and quote the first line.

---

## 13. Mixing beacons.ai bio links with linktr.ee in the same batch without pre-classifying

**Looks like:** batch contains 6 creators; 2 have `beacons.ai/*`, 3 have `linktr.ee/*`, 1 has `marcusk.dev` direct.

**Why bad:** beacons.ai → Cloudflare wall (must skip WebFetch, use WebSearch cache). linktr.ee → renders fine (WebFetch works, then recursively follow sub-links). Direct domain → WebFetch the page. Each requires a different code path; the sub-agent gets confused.

**Do instead:** pre-classify `bio_link_url` into {aggregator, brand-built, app-store, direct-domain, dead} BEFORE dispatching the sub-agent. Pass the classification in the agent prompt so each creator gets the right path. The orchestrator script handles this.

---

## 14. Trying to fetch the IG profile API directly

**Looks like:** `WebFetch("https://i.instagram.com/api/v1/users/<id>/info/")` or `curl https://www.instagram.com/<username>/?__a=1`.

**Why bad:** Instagram rate-limits unauthenticated requests aggressively. Returns 401 or 429 within 5 calls. CAPTCHAs and IP bans follow.

**Do instead:** always go through Kimi Web Bridge (logged-in Chrome). That's the only reliable way to read bios at scale. The IG web UI is what Kimi renders.

---

## 15. Using DM-template columns from a previous run as email templates

**Looks like:** the cohort CSV has a `dm_template` column from `ambassador_top30_outreach.csv`; you reuse it for email bodies.

**Why bad:** DM templates are 2-3 sentences, casual, emoji-heavy. Email templates are 5-8 sentences, structured (What you get / What we ask), no emojis. They're different formats.

**Do instead:** maintain separate templates per channel. The skill outputs a `personalization_seed` field per creator — a 1-sentence hook — that the user pastes into their email tool of choice (gws, Instantly, Smartlead). The template lives in the email tool, not in the CSV.

---

## 16. Setting `email_local_part=personal` for `noreply@` or `press@`

**Looks like:** the local-part classifier includes `press` → block. But `noreply@company.com` is also a dead letter sink — never reaches a human.

**Why bad:** `noreply@` emails will bounce silently. You never know you wasted a send.

**Do instead:** explicit blocklist: `noreply`, `no-reply`, `donotreply`, `mailer-daemon`. These look like mailboxes but are auto-generated.

---

## 17. Caching a creator's bio without a TTL

**Looks like:** you cache the snapshot for a future run. Three weeks later, the creator rotates their bio link.

**Why bad:** stale cache = wrong email = wrong send. Worse, you don't notice the cache is stale.

**Do instead:** 30-day TTL on cached bios. After 30 days, re-snapshot. Most bios don't change in 30 days; those that do, you want to catch.

---

## 18. Sending a 100-creator blast without a human review gate

**Looks like:** the skill produces `creator_emails.csv` with 90 send-ready rows; you immediately send all 90.

**Why bad:** one mistake (wrong person, wrong bio, typo in email) goes out to 90 strangers. Reputation damage compounds.

**Do instead:** default mode is `--review-first` — the skill produces the CSV, then waits for user OK before any send. Only `--auto-send` mode bypasses review, and even then, batches send in chunks of 10 with a pause for sanity check.

---

## 19. Logging bridge calls with raw email bodies

**Looks like:** the sub-agent logs `WebFetch result for marcusk.dev: "...I'm Marcus, reach me at marcusk8842@gmail.com..."` to stdout.

**Why bad:** PII in logs. If logs are stored in plaintext, GDPR right-to-erasure becomes hard. Also: serializes email harvesting into logs that shouldn't have it.

**Do instead:** log only the email address + source URL, never the full body. Bodies stay ephemeral. If you need the body for verification, hash it (`sha256(body)[:16]`) and log the hash.

---

## 20. Assuming `gws` OAuth is still valid

**Looks like:** you write `send_email.py` calling `gws gmail +send`, run it, get "OAuth token expired" 30 seconds later.

**Why bad:** gws uses a refresh token on the Mac Pro at `~/.config/gws/token.json`. It expires every ~6 months. The skill should check before sending.

**Do instead:** the `gws` skill's reference doc has the OAuth setup. Reference it on first send; check the refresh token validity at the start of the campaign.