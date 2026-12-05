# Local Business Leads Scraper: business emails, phones and lead scores by city

**Get local business leads by category and city:** name, address, phone, website, social profiles, an MX-checked business email wherever the business's own site publishes one, and a 0-100 lead score on every row. A local business email scraper and business leads scraper you can call from Python, from the command line or with one `curl` request.

**How it works, plainly:** this repository is a small client. The scraping is done by [Local Business Leads](https://apify.com/flash_scraper/local-business-leads), the Actor we publish on Apify as `flash_scraper/local-business-leads`. It runs in **your own Apify account with your own API token**, and **Apify bills your account**: from $5.00 per 1,000 leads on the Free plan, plus $0.00005 per run, and less per lead on paid Apify plans (see [Pricing](#pricing) and the Actor's [pricing tab](https://apify.com/flash_scraper/local-business-leads/pricing)).

Businesses are found on OpenStreetMap, then each business's own public website is read for emails, phones and social profiles. It does not scrape Google Maps, and it needs no proxy and no other API key.

## What you get for each business

| Field | What it holds |
|---|---|
| `name`, `address`, `city`, `state`, `postal_code`, `country`, `latitude`, `longitude` | The listing, from OpenStreetMap |
| `phone`, `phones` | The OpenStreetMap phone number, plus up to 8 `tel:` numbers from the business's own site |
| `website`, `domain` | The business website and its bare domain |
| `email`, `emails` | The primary email and up to 10 addresses found on the business's own site |
| `email_status` | `deliverable`, `risky` or `undeliverable` from an MX check over DNS (on by default; `found` when the address was not checked); `missing` when no email was found |
| `email_type` | `own_domain`, `free_mail`, `third_party` (on a domain other than the website, such as the marketing agency's or web designer's; check these by hand) or `unknown` |
| `facebook`, `instagram`, `linkedin`, `twitter`, `youtube` | Profile URLs the business's site links to |
| `website_platform`, `tech`, `has_meta_pixel`, `has_google_ads_tag` | WordPress, Wix, Shopify, Squarespace and more; marketing and booking tools found on the site |
| `lead_score`, `lead_grade` | 0-100 and A-F: how complete and reachable the lead is. Not a customer rating |
| `google_maps_url`, `osm_url`, `attribution` | A Google Maps search link for the business, its OpenStreetMap record, and the OpenStreetMap licence notice |

73 columns in all, the same columns on every row (keep fewer with `outputFields`). The [Actor page](https://apify.com/flash_scraper/local-business-leads) documents each one.

## Quick start: Python

```bash
pip install apify-client   # the official Apify client, version 3 (Python 3.11+)
export APIFY_TOKEN=...     # your own token: Apify Console > Settings > API & Integrations
```

```python
import os
from decimal import Decimal
from apify_client import ApifyClient
client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/local-business-leads").call(
    run_input={"category": "dentist", "location": "Austin, TX", "maxItems": 25, "onlyWithEmail": True},
    max_total_charge_usd=Decimal("0.25"),  # the most this run may charge your Apify account
)
for lead in client.dataset(run.default_dataset_id).iterate_items():
    print(lead["name"], lead["email"], lead["phone"], lead["lead_grade"])
```

With `onlyWithEmail` on, only businesses with an email found are delivered and billed, so these 25 leads cost at most $0.12505 on the Free plan. The same script is [`examples/quickstart.py`](examples/quickstart.py). Your token is on the [API & Integrations](https://console.apify.com/settings/integrations) page of Apify Console. On Python 3.9 or 3.10, use the dependency-free client in this repo instead ([below](#command-line-client-in-this-repo)).

## Quick start: one curl request

```bash
curl -X POST "https://api.apify.com/v2/actors/flash_scraper~local-business-leads/run-sync-get-dataset-items?timeout=280&format=csv" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"category": "dentist", "location": "Austin, TX", "maxItems": 10, "onlyWithEmail": true}' \
  -o leads.csv
```

This endpoint waits at most 300 seconds for the run (after that it answers HTTP 408), so the URL sets a 280-second run `timeout`: the Actor plans its crawl inside its own timeout and delivers what it found by then. Drop `format=csv` to get JSON. For bigger pulls, start the run and poll it instead, as the Python example above and the command-line client below do.

## Command-line client in this repo

Plain Python 3.9+, no dependencies. From a clone of this repository:

```bash
export APIFY_TOKEN=...
python -m local_business_leads --category dentist --location "Austin, TX" \
    --max-items 25 --only-with-email --output leads.csv
```

- `--category` and `--location` can be repeated: every category is searched in every city, in one run.
- Filters: `--only-with-email`, `--only-verified-email`, `--only-with-website`, `--require-phone`, `--skip-closed`, `--expand-nearby`, `--exclude-chains`, `--only-new`. Any other Actor field goes in `--input '{"maxScore": 45}'` or `--input @input.json`.
- `--max-items` defaults to 25 here (an API call without `maxItems` gets the Actor's own default of 100).
- `--max-charge-usd 0.50` caps what the run may charge. `--dry-run` prints the input and sends nothing.
- `--output` writes CSV, JSON or JSONL, picked from the file extension or `--format`. `--view email_ready` downloads only the columns of one of the Actor's output views.
- `--from-run RUN_ID` downloads a finished run again without starting a new one.
- Progress and the Actor's own one-line summary go to stderr. Exit code 0 means the run succeeded, including a run that found 0 leads; 1 means the run failed or the API refused; 2 means bad arguments or no token; 3 means the run is still going (`--wait-secs` ran out, or `--from-run` of an unfinished run); it keeps running in your account.

`pip install .` also installs it as a `local-business-leads` command. As a library:

```python
from local_business_leads import LeadsClient

result = LeadsClient().run({"category": "dentist", "location": "Austin, TX", "maxItems": 25})
print(result.status, len(result.items), result.status_message)
```

The tests mock the Apify API on localhost, so they need no token and no network: `python -m unittest discover -s tests`.

## Inputs

The input is the Actor's own JSON input. These are the fields most searches use; the default is what the Actor does when an API call leaves the field out.

| Field | Type | Default | What it does |
|---|---|---|---|
| `category` | string | `"dentist"` | Business type in plain English: `dentist`, `hair salon`, `HVAC contractor`, `medspa`. A comma-separated string means several |
| `location` | string | `"Austin, Texas"` | City with region or country: `Austin, TX`, `Lyon, France` |
| `countryCode` | string | none | Pins the city lookup to a country, as an ISO code such as `us` or `gb` (`Cambridge` exists in both) |
| `categories`, `locations` | string[] | none | Several categories and cities in one run, every category in every city (at most 25 pairs); `maxItems` is shared |
| `maxItems` | integer | `100` | Most leads to deliver and bill, 1 to 10,000. A ceiling, not a promise |
| `onlyWithEmail` | boolean | `false` | Deliver and bill only businesses with an email found |
| `onlyVerifiedEmail` | boolean | `false` | Only rows whose email graded `deliverable` or `risky` |
| `onlyWithWebsite` | boolean | `false` | Only businesses that list a website |
| `onlyWithoutWebsite` | boolean | `false` | Only businesses with no website, for a first-website pitch list |
| `requirePhone` | boolean | `false` | Only businesses with a phone number |
| `requireAnyContact` | boolean | on unless you send `false` | Drops businesses with no phone, no email and no social profile |
| `onePerBusiness` | boolean | on unless you send `false` | One row for a business whose branches share one website; the folded branches are not billed |
| `skipClosed` | boolean | `false` | Drops places mapped as closed |
| `expandNearby` | boolean | `false` | Widens the search in rings (up to about 150 km) when the city runs out; widened rows say so in `query_location` |
| `excludeChains` | boolean | `false` | Drops chain outlets (businesses carrying an OpenStreetMap brand tag) |
| `excludeKeywords` | string[] | none | Drops businesses whose name contains any of these |
| `websitePlatforms` | string[] | none | Only businesses whose site runs one of these, e.g. `["Wix", "GoDaddy"]` |
| `minScore`, `maxScore` | integer | `0`, none | Lead-score floor and ceiling. `maxScore: 45` finds a thin web presence: a redesign pitch list |
| `onlyNewBusinesses` | boolean | `false` | For schedules: later runs of the same search deliver only businesses not delivered before |
| `websiteList` | string[] | none | Your own domains: map discovery is skipped and each site is crawled, checked and scored |
| `searchRadiusKm`, `centerLat`, `centerLon` | number | none | Search a 1-100 km circle around a point instead of a city |
| `outputFields` | string[] | all 73 | Keep only these columns (`name` and `attribution` always stay) |

Every filter runs before a lead is billed. All fields and their limits: [input schema](https://apify.com/flash_scraper/local-business-leads/input-schema).

## Example output

One real row from a run on 2026-12-04: a private test copy of the Actor (the code of the live build 0.1.106), started through this repo's CLI with the input `{"category": "dentist", "location": "Austin, TX", "maxItems": 5}`. It is trimmed to the main fields; the row's other columns, and the run's other four rows, are in [`examples/dentist-austin-tx.json`](examples/dentist-austin-tx.json).

```json
{
  "name": "Canvas Dental",
  "category": "dentist",
  "address": "8517, Farm to Market Road 1826, Austin, TX, 78737",
  "city": "Austin",
  "state": "TX",
  "postal_code": "78737",
  "country": "United States",
  "phone": "+1-512-646-4505",
  "website": "https://canvasdental.com/",
  "domain": "canvasdental.com",
  "email": "smile@canvasdental.com",
  "email_status": "deliverable",
  "email_provider": "Other / self-hosted",
  "email_type": "own_domain",
  "contact_page_url": "https://canvasdental.com",
  "facebook": "https://www.facebook.com/canvasdental",
  "website_platform": "WordPress",
  "platform_version": "7.1.5",
  "tech": ["Google Analytics", "Yelp Reviews"],
  "has_meta_pixel": false,
  "has_google_analytics": true,
  "website_title": "Home – Canvas Dental",
  "mobile_viewport": true,
  "lead_score": 90,
  "lead_grade": "A",
  "lead_tier": "hot",
  "score_breakdown": {"email": 40, "phone": 20, "website": 15, "socials": 5, "signals": 10, "signals_from": ["website_platform", "tech"]},
  "source": "OpenStreetMap",
  "attribution": "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)",
  "google_maps_url": "https://www.google.com/maps/search/?api=1&query=Canvas%20Dental%2C%208517%2C%20Farm%20to%20Market%20Road%201826%2C%20Austin%2C%20TX%2C%2078737",
  "osm_url": "https://www.openstreetmap.org/node/3876692988",
  "osm_last_edited": "2019-12-17"
}
```

That run returned 5 businesses, 4 of them with an email. Its `info@` and `contact@` addresses graded `risky`, which is how the Actor grades role addresses such as `info@`; this row's `smile@` address graded `deliverable`.

## Pricing

Pay per event, billed by Apify to the account whose token starts the run. Read from the Actor's live pricing on 2026-12-04:

| Event | Free plan | Paid plans |
|---|---|---|
| Lead (one delivered business) | $0.005, i.e. $5.00 per 1,000 | $0.0045, $0.004 or $0.0035 per lead, depending on your plan's discount tier |
| Actor start | $0.00005 per run (one event per GB of run memory, minimum one; one at the default 512 MB) | $0.00005 |

- So: from $5.00 per 1,000 leads on the Free plan, and from $3.50 per 1,000 on the paid plans with the largest discount.
- Every filter runs before a lead is billed, and a run that finds nothing bills no leads.
- Cap a run's spend with `maxTotalChargeUsd`: `max_total_charge_usd` in apify-client, `--max-charge-usd` in this CLI.
- The [pricing tab](https://apify.com/flash_scraper/local-business-leads/pricing) is authoritative if anything here disagrees with it.

## Limits

- **Not Google Maps.** Listings come from OpenStreetMap, so there are no Google star ratings or review counts. `rating` and `review_count` are filled only when a business publishes them in its own website markup, so most rows have none.
- **Coverage follows OpenStreetMap.** Businesses with premises a mapper walks past (restaurants, cafés, dentists, pharmacies, hairdressers, gyms, hotels, shops) are mapped densely; trades run from a van or a home office are thin. In the Actor's own measurement the Austin area held 171 dentists but 9 plumbers and 5 electricians.
- **Not every business publishes an email.** In the Actor's 2026-11-01 test of 25 Austin dentists with a website, 8 had one. Turn on `onlyWithEmail` to be billed only for rows that carry an email.
- **Email checks run over DNS only.** Syntax, MX records, role addresses and disposable domains are checked; no mailbox is probed over SMTP, so an address on a catch-all domain, or a mailbox deleted from a domain that still receives mail, can grade `deliverable`.
- **`maxItems` is a ceiling.** A small city can run out of matching businesses; the run's status message then says so with the counts. `expandNearby` widens the search.
- **Some websites cannot be read.** Sites are crawled from datacenter IPs, and `website_platform_status` says what happened on each row, for example `site_blocked` (the site answered and refused: a 403, a bot-check page or a login wall) or `site_unreachable` (nothing answered).
- **Freshness.** Website fields are crawled live during the run; the map half is as fresh as the last mapper edit, which each row states in `osm_last_edited`.
- **Size.** Up to 10,000 leads and 25 category-city pairs per run; the Actor's input docs put throughput at roughly 1,300-2,000 businesses per hour.

## FAQ

**Is this a Google Maps scraper?**
No. It finds businesses on OpenStreetMap and reads each business's own public website; no Google page is scraped. Each row's `google_maps_url` is a ready-made Google Maps search link for that business if you want to look it up there.

**How much do 1,000 local business leads cost?**
$5.00 on the Apify Free plan ($0.005 per lead), less on paid plans, plus $0.00005 per run. Filters run before billing, so with `onlyWithEmail` on, every billed row carries an email.

**What do I need to run it?**
An Apify account and its API token in `APIFY_TOKEN`. No proxy, no other API key and no login to any website. The runs, the data and the bill are all in your Apify account.

**Are the emails verified?**
By default every email gets an MX check over DNS and is graded `deliverable`, `risky` (role addresses such as `info@` grade `risky`) or `undeliverable`; `onlyVerifiedEmail` keeps only the first two. No SMTP probe is made, so a catch-all domain can still pass.

**Can I export local business leads to CSV?**
Yes: `--output leads.csv` in this CLI, `format=csv` on the API as in the curl example, or the Export button on the run in Apify Console.

**Can I enrich my own list of business websites?**
Yes. Send `websiteList` (in the CLI, `--website example.com`, repeatable) and map discovery is skipped: each site is crawled, its emails checked and the row scored, and a site with no phone, email or social profile is dropped before billing unless you send `requireAnyContact: false`. Those rows carry `source: "user_supplied"`.

## Guides

- [Local Business Leads with Verified Emails, No Google Maps](https://zakriaz.github.io/flash-scrape-blog/local-business-leads-verified-emails/): local business leads with MX-checked emails from OpenStreetMap and business websites.
- [Best Lead Scraping APIs on Apify in 2026, Compared](https://zakriaz.github.io/flash-scrape-blog/best-lead-scraping-apis-apify-2026/): a dated comparison of lead scraping APIs on the Apify Store.

## Data sources and licence

Business listings: © OpenStreetMap contributors, under the [Open Database License (ODbL) 1.0](https://www.openstreetmap.org/copyright). Every map-derived row carries `source` and `attribution`; keep them if you republish the data. Emails, phones in `phones`, social profiles, platform and tech come from each business's own public website, not from OpenStreetMap.

This client's code is MIT-licensed ([LICENSE](LICENSE)). The Actor runs on Apify and is billed per use; its code is not part of this repository.
