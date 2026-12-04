"""Local business leads (emails, phones, websites, lead scores) by category and city.

A small, dependency-free client for the Local Business Leads Actor on Apify
(https://apify.com/flash_scraper/local-business-leads). Runs execute in your own Apify
account with your own API token (``APIFY_TOKEN``), and Apify bills that account.
"""

from ._version import __version__
from .client import (
    ACTOR_ID,
    ACTOR_URL,
    DATASET_VIEWS,
    TERMINAL_STATUSES,
    ApifyError,
    LeadsClient,
    RunNotFinished,
    RunResult,
    build_input,
    normalize_actor_id,
)

__all__ = [
    "ACTOR_ID",
    "ACTOR_URL",
    "DATASET_VIEWS",
    "TERMINAL_STATUSES",
    "ApifyError",
    "LeadsClient",
    "RunNotFinished",
    "RunResult",
    "__version__",
    "build_input",
    "normalize_actor_id",
]
