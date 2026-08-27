# Output Schema

The skill writes `creator_emails.csv` with the canonical column set below. All columns are populated by the pipeline; nullable columns use empty string in CSV (not the literal `null`).

## Columns

| Column | Type | Description |
|---|---|---|
| `username` | string | IG handle, lowercase, no `@` |
| `display_name` | string | from IG profile snapshot |
| `bio_text` | string | FULL bio text from Kimi snapshot AFTER "more" click |
| `bio_link_url` | string \| empty | the URL the creator chose in IG bio (canonical) |
| `follower_count` | int | parsed from "5,442" → 5442 |
| `email` | string \| empty | the *best* contact email found |
| `email_source` | enum | see below |
| `email_source_url` | string \| empty | the URL the email was extracted from |
| `email_local_part` | enum | `personal` \| `generic` — drives the send gate |
| `confidence` | enum | `high` \| `medium` \| `low` \| empty |
| `method_used` | enum | `B` \| `B+C` \| `B+A` \| `B+A+C` \| `A only` \| empty |
| `alt_contact` | string \| empty | pipe-delimited list — see below |
| `phone` | string \| empty | if phone was found, normalized to E.164 |
| `dm_keyword` | string \| empty | literal keyword in "DM X" prompts |
| `personalization_seed` | string \| empty | 1-sentence hook for the email body |
| `bio_link_unreachable` | bool | true if bio link domain failed (NXDOMAIN, 403, timeout) |
| `is_minor` | bool | hard-skip flag (age < 16) |
| `is_brand_account` | bool | org account, not a person |
| `send_ready` | bool | computed: `confidence=high AND email_local_part=personal AND NOT is_minor AND NOT is_brand_account AND email != ""` |
| `notes` | string | one-line human note (anything blocking / surprising) |

## email_source enum

| Value | Trigger |
|---|---|
| `instagram_bio` | email found in IG bio text (regex hit) |
| `bio_link` | literal `mailto:` on the bio-linked page |
| `bio_link_subpage` | email found on `/contact`, `/about`, `/imprint`, etc. of bio link |
| `privacy_page` | email found on `/privacy` or `/legal` (GDPR-mandated) |
| `personal_site` | email found on a WebSearch-discovered personal site |
| `resume` | email listed in ArtStation / personal portfolio resume page |
| `aggregator` | email found via linktr.ee / about.me / beacons.ai sub-link |
| `websearch` | email from a search snippet that wasn't re-verified |
| empty | no email found |

## email_local_part classifier

```python
GENERIC_PREFIXES = {
    "support", "info", "hello", "contact", "office",
    "admin", "sales", "team", "noreply", "no-reply",
    "donotreply", "press", "media", "mailer-daemon",
}

def classify_local_part(email: str) -> str:
    local = email.split("@")[0].lower()
    if local in GENERIC_PREFIXES:
        return "generic"
    return "personal"
```

## confidence scoring

```python
def score_confidence(email: str, source: str, occurrences: int) -> str:
    if source in ("instagram_bio", "bio_link", "privacy_page"):
        return "high"  # explicit, self-authored
    if source == "bio_link_subpage" and occurrences >= 3:
        return "high"  # repeated on page
    if source == "resume":
        return "high"
    if source == "bio_link_subpage":
        return "medium"
    if source == "personal_site":
        return "medium"  # need to verify it's the right person
    if source == "aggregator":
        return "medium"
    if source == "websearch":
        return "low"
    return "low"
```

## alt_contact format

Pipe-delimited list. Each entry is `kind:value`:

| Kind | Example | When to record |
|---|---|---|
| `dm_keyword` | `dm_keyword:AUDIT` | bio says "DM 'X' = …" |
| `whatsapp` | `whatsapp:+27600001234` | bio or bio link has WhatsApp number |
| `phone` | `phone:+911234567890` | phone number not labeled WhatsApp |
| `linkedin` | `linkedin:linkedin.com/in/john-doe` | LI URL visible |
| `github` | `github:octocat` | GitHub username in bio |
| `twitter` | `twitter:@handle` | X/Twitter handle visible |
| `youtube` | `youtube:@devikaa_ai` | YT handle visible |
| `substack` | `substack:devikaa.substack.com` | Substack URL visible |
| `addr` | `addr:123 Main St, Mumbai` | physical address visible |
| `website` | `website:jordanmillstudio.com` | creator's other website |

Example:

```
dm_keyword:AUDIT | linkedin:au.linkedin.com/in/mayaross-example | website:thrivewear.app
```

## personalization_seed

A 1-sentence hook for the email body. Generated from:
- If `post_caption` is in the input CSV and non-empty: use the first sentence of the most recent post caption.
- Else: extract the first noun phrase from `bio_text` (e.g., "the $15k-by-Dec Tiny Business Empire challenge").
- Else: leave empty.

Example:

```
Saw your $15k-by-Dec Tiny Business Empire series — the transparency is exactly the kind of thing we'd amplify.
```

## should_send (send gate)

```python
def should_send(row: dict) -> bool:
    if row.get("is_minor"): return False
    if row.get("is_brand_account"): return False
    if row.get("email_local_part") != "personal": return False
    if row.get("confidence") != "high": return False
    if not row.get("email"): return False
    if row["email"].startswith("noreply"): return False
    return True
```

## Sample rows

**HIGH-confidence ready to send:**

```csv
username,display_name,bio_text,bio_link_url,follower_count,email,email_source,email_source_url,email_local_part,confidence,method_used,alt_contact,phone,dm_keyword,personalization_seed,bio_link_unreachable,is_minor,is_brand_account,send_ready,notes
jordanmillstudio,Jordan Mills | Video Marketing,"Building client acquisition systems through content | Driving clients & growth for brands | Business: jordanmillstudio@gmail.com | Follow for systems ⬇️ | 🔗 jordanmillstudio.com",https://jordanmillstudio.com,231,jordanmillstudio@gmail.com,instagram_bio,https://www.instagram.com/jordanmillstudio/,personal,high,B,linkedin:linkedin.com/in/jordan-mills-example | website:jordanmillstudio.com,,,Saw your client-acquisition-systems content — the systems angle is sharp.,false,false,false,true,"Email in truncated bio revealed after clicking 'more'. Verified account."
```

**MEDIUM-confidence — do NOT auto-send:**

```csv
mayaross,Maya,"building @thrivewear - the platform for clothing hire | declined 1k/day to back myself 🤷‍♀️ | yes i'm a software engineer 👩‍💻",https://about.thrivewear.app,3179,hello@thrivewear.app,bio_link,https://about.thrivewear.app,generic,medium,B+C,linkedin:au.linkedin.com/in/mayaross-example | website:thrivewear.app,,,Saw you declined 1k/day to back yourself — love the conviction.,false,false,false,false,"Company mailbox — not personal. Founder of Thrivewear. Better to DM @thrivewear handle."
```

**No email found — alt_contact only:**

```csv
junowave_,juno 🦋,"building a startup on pure delusion and obsession ✨ for Signalist, a source based social media platform fighting misinformation - join my waitlist 🪼",https://tally.so/r/sample123,1269,,,,low,B+C+A,dm_keyword:waitlist | instagram:@junowave_ | website:getsignalist.com,,,,Source-based social media fighting misinformation.,false,false,false,false,"Founder of Signalist. getsignalist.com unreachable (timeout). DM-only funnel via waitlist."
```

**Minor — hard-skip:**

```csv
iamriyacodes,Riya Sharma | Ai Developer,"14 y/o learning AI development | Sharing what I build + what I learn",https://github.com/samplecode99,0,,,,null,B+C+A,github:samplecode99 | linkedin:linkedin.com/in/riya-sharma-example | instagram:@code__sample,,,N/A,false,true,false,false,"14 y/o minor — hard-skip per GDPR-K / COPPA / CAN-SPAM."
```