# Examples

| File | What it is |
|---|---|
| [`quickstart.py`](quickstart.py) | The 10-line quick start from the main README, using the official `apify-client` package |
| [`dentist-austin-tx.json`](dentist-austin-tx.json) | Real output: every row and all 73 columns of one test run |

## Where `dentist-austin-tx.json` comes from

A run on 2026-12-04 of a private test copy of the Actor (the code of the live build 0.1.106), started with this repository's CLI. `--actor` pointed the CLI at that copy; without it, the same command runs the public Actor in your own account:

```bash
python -m local_business_leads --category dentist --location "Austin, TX" --max-items 5 --output dentist-austin-tx.json
```

That sends the input `{"category": "dentist", "location": "Austin, TX", "maxItems": 5}`. The run succeeded with 5 businesses, 4 of them with an email and all 5 with a phone. Two test runs of this input took 45 and 96 seconds.

## What was changed before publishing it

To keep individuals' personal data out of this repository, five values were changed. Everything else is exactly as the Actor returned it:

| Row | Field | Change |
|---|---|---|
| Aloha Dental | `website_title` | three dentists' names replaced with `[dentists' names removed]` |
| Kunik Orthodontics | `website_description` | the orthodontist's name replaced with `[name removed]` |
| Kunik Orthodontics | `facebook` | a page named after the orthodontist, set to `null` |
| Dental Smiles Family and Cosmetic | `linkedin`, `youtube` | personal profiles, set to `null` |

`lead_score` and `score_breakdown` are as the Actor computed them, before these changes. Every email left in the file is a role or company mailbox.

## Things to notice in the rows

- `email_status`: the `info@` and `contact@` addresses graded `risky` (the Actor grades role addresses such as `info@` that way); `riverside@` and `smile@` graded `deliverable`. The last row has no email at all, so its `email_status` is `missing`.
- `email_type: third_party` on Kunik Orthodontics comes with `email_domain_match: false`: the email is on a different domain than the website. The Actor scores such an address at half weight; check rows like this by hand.
- `copyright_year_stale` (an out-of-date copyright year in the footer) and `mobile_viewport` (whether the homepage declares a mobile viewport) are in the Actor's `web_agency` output view, next to `has_meta_pixel` and `has_google_ads_tag`.
- `attribution` carries the OpenStreetMap licence notice. Keep it if you republish the data.
