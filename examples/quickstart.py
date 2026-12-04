"""Local business leads with emails, through the official Apify Python client.

    pip install apify-client   # version 3, which needs Python 3.11+
    export APIFY_TOKEN=...     # your own token: Apify Console > Settings > API & Integrations
    python examples/quickstart.py

The run happens in your Apify account and Apify bills it: at most 25 leads here,
$0.12505 at most on the Free plan ($0.005 per lead plus the $0.00005 start).
"""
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
