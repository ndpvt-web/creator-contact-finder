# Edge Cases

The full set of edge cases hit during the fielded run, with detection + handling for each. Each entry: **case → detection → handling**.

---

## 1. Cloudflare 403 on bio link (beacons.ai, framer.website, carrd.co)

**Detection:** WebFetch returns HTTP 403 with "Just a moment..." interstitial.

**Handling:** Skip WebFetch. Don't retry. Mark `bio_link_unreachable=true`. Try WebSearch for the cached version (`"creator name" site:beacons.ai`) — Google caches the page text. If that fails, skip to Step A. Optionally use Kimi to render (logged-in Chrome sometimes gets past Cloudflare; unreliable — don't depend on it).

---

## 2. NXDOMAIN / parked domain

**Detection:** `getent hosts <domain>` returns nothing; WebFetch returns "parked" or "for sale" page.

**Handling:** Mark `bio_link_unreachable=true`. Note in `notes`. Search for the company name on X / Crunchbase / ProductHunt (no `site:` operator). If nothing, mark `email=null` and surface as DM-only outreach candidate.

---

## 3. Business account with Contact button

**Detection:** Kimi snapshot has a button named "Contact" or "Email".

**Handling:** Click the button. The modal or follow-on page exposes the email. Capture as `email_source=instagram_bio, confidence=high`.

---

## 4. DM-only funnel

**Detection:** bio regex matches `/DM ["']([^"']+)["']/i` or `/comment.*resource/i`. Example: "Comment any video = free resource. DM 'AUDIT' = where AI fits your biz".

**Handling:** Record `dm_keyword:<keyword>`. Mark `confidence=low, email=null`. Skip in email outreach (they explicitly funnel to DM). Route to `instagram-ai-manager` for DM automation. Surface in CSV as DM-candidate.

---

## 5. Personal IG with handle-only bio link

**Detection:** bio LINK node name starts with `@` (e.g., `@marcusk.d` → `@devstudioxyz`).

**Handling:** Treat the handle as a company name. Search `<handle>.com`, `<handle>.app`, `<handle>.io`, `<handle>.co`, `<handle>.studio`, `<handle>.life`, `<handle>.xyz` in that order. WebFetch whichever resolves. Apply Step C.2 logic to that page.

---

## 6. Minors (< 16)

**Detection:** bio regex `(\d{1,2})\s*y\/?o` matches with parsed age < 16; OR explicit "minor/teen/school/high-school/junior-year/9th-grade" mention.

**Handling:** **Hard skip email outreach.** Mark `is_minor=true`. Compliance: GDPR-K (under-16), COPPA (under-13), CAN-SPAM, FTC Endorsement Guides. Default age cutoff is 16; user can override to 18 via `--min-age` flag. Optionally record for non-email campaigns (DM, in-person) if the user explicitly opts in.

---

## 7. Verified accounts with truncated bio

**Detection:** blue-checkmark visible + bio length looks suspiciously short (< 200 chars) for a verified account.

**Handling:** ALWAYS click "more" before WebFetch. Verified accounts *especially* tend to put the email at the end (after "Business:" or "Press:" lines). Example: `@jordanmillstudio` revealed `jordanmillstudio@gmail.com` after the "more" click.

---

## 8. WhatsApp-only creators

**Detection:** phone regex matches `+<country> <digits>` AND bio labels it "WhatsApp" or bio link goes to `wa.me/<number>` or `whatsapp.com/channel/...`.

**Handling:** Capture phone as `whatsapp:+<intl>` in `alt_contact`. Normalize to E.164 (`+27600001234`, no spaces). Treat as MEDIUM-confidence outreach via WhatsApp, not email. Don't put in cold-email list.

---

## 9. YouTube-only / Substack-only / Medium-only creator

**Detection:** bio link domain is `youtube.com`, `substack.com`, `medium.com`, `gumroad.com`, `stan.store`, `producthunt.com`.

**Handling:** Fetch `<url>/about` for YouTube (often has "Business inquiries: ..."). Fetch the creator's profile/about page for Substack/Medium/Gumroad (footer often has email). For Stan Store, fetch the `/about` page. For ProductHunt, fetch the maker's profile.

---

## 10. Login-walled bio link (Facebook, Notion public-but-gated, LinkedIn)

**Detection:** WebFetch returns login wall (FB), JS-gated Notion page, or LinkedIn PII guardrail (HTTP 1027).

**Handling:** For Facebook, try `m.facebook.com/<handle>` (mobile is less gated). For Notion, fetch via Kimi (real browser renders the JS). For LinkedIn, **drop entirely** — PII guardrail makes WebSearch useless; if user is logged in to LinkedIn in Chrome, use Kimi; otherwise skip.

---

## 11. Aggregator bio link (linktr.ee, about.me, lnk.bio, beacons.ai, stan.store, cms.visionbio.io)

**Detection:** link domain matches the aggregator list.

**Handling:** Fetch the aggregator page. Look for sub-links (the creator's own domain, social profiles, contact form). Recursively apply Step C.2 to each "channel" the aggregator lists. The creator's own domain listed there is the highest-confidence path.

---

## 12. Privacy-policy-derived email

**Detection:** WebFetch on `/privacy` or `/legal` returns a `mailto:` or "Contact us: ..." line.

**Handling:** Mark `email_source=privacy_page, confidence=high`. GDPR/CCPA require this to be a real, monitored inbox — high trust. Example: `@ninafel.io` → `trackyapp.life/privacy` → `nina@trackyapp.life` → HIGH.

---

## 13. App-store-derived email (Play Store "Contact developer", App Store "Developer Website")

**Detection:** bio_link_url ends in `play.google.com/store/apps/details?id=...` OR `apps.apple.com/...`.

**Handling:** For Play Store: fetch the app listing → look for "Contact developer" or developer website link → WebFetch that. For App Store: fetch the listing → "Developer Website" link → WebFetch that. The developer website usually has a `/contact` page.

---

## 14. Generic mailboxes (support@, hello@, info@, contact@)

**Detection:** email local-part ∈ {support, info, hello, contact, office, admin, sales, team, noreply, no-reply, donotreply, press, media, mailer-daemon}.

**Handling:** Set `email_local_part=generic`. Send gate blocks by default. Surface in `notes` as "company contact, not personal". User can override per-cohort via `--include-generic-mailboxes` flag.

---

## 15. Handle aliasing (OCR variant, misspelling, duplicate)

**Detection:** CSV `username` has odd characters, slight misspelling, or appears in multiple rows.

**Handling:** Normalize: lowercase, strip `@`, remove underscores for comparison. Run Levenshtein distance check across the cohort for distance ≤ 2. Dedup by normalized username; if duplicates, keep the row with the most non-empty fields.

---

## 16. Brand account, not a person

**Detection:** bio says "Foundation/Organization/Company/Official/Team" with no personal pronouns and no specific project name. Or follower_count > 50K with org-style bio. Examples: `@globalyouthprize`, `@thecodebrothers`, `@venturecollective`.

**Handling:** Mark `is_brand_account=true`. Skip personal outreach. Different playbook: sponsorship decks, partnerships email, usually a contact form on their site. Note: don't auto-skip — the user may want to reach out as a brand.

---

## 17. Already-contacted creator (deduplication across runs)

**Detection:** same `username` (or normalized handle) appears in multiple batches in the current run, OR appears in a `do-not-contact.csv` file from a previous run.

**Handling:** For within-run dedup: keep the row with the most non-empty fields. For cross-run: read `do-not-contact.csv` (if it exists at the path given by `--do-not-contact-path`); skip any matches. User can populate this file after each campaign with creators who said "no" or "stop".

---

## 18. Bio link is a third-party about.me / linktr.ee with 20+ channels

**Detection:** aggregator bio link has many sub-links (typical creator-economy setup).

**Handling:** Don't try every channel — pick the top 3 by likelihood: (1) creator's own domain if listed, (2) Twitter/X handle, (3) email service (Substack, Gumroad). Process those 3; if all fail, mark `confidence=low` and move on.

---

## 19. Bio link goes to a platform the creator abandoned (old website)

**Detection:** bio link resolves but the page says "this project has been discontinued" or similar.

**Handling:** Don't trust the bio link in this case. WebSearch for the creator's name + current project (look at their recent posts). The current project is more likely to have a working contact path.

---

## 20. Creator has multiple emails on different platforms

**Detection:** Step B finds email A in bio; Step C.5 finds email B on YouTube About; Step A finds email C on personal site.

**Handling:** Use this priority order:
1. Email in IG bio (self-authored, most trusted)
2. Literal `mailto:` on bio-linked page (explicit, trusted)
3. Email on `/privacy` or `/legal` of bio-linked page (GDPR-mandated)
4. Email on resume / portfolio (explicit)
5. Personal gmail matching the founder's name
6. Anything else

Lower-priority emails are recorded in `notes` but not used.