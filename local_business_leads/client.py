"""Dependency-free Python client for the Local Business Leads Actor on Apify.

The scraping does not happen on your machine. Every run executes on Apify, in the Apify
account that owns the API token you pass (or the ``APIFY_TOKEN`` environment variable),
and Apify bills that account per lead delivered, plus a small start fee per run. This module
only starts the run, waits for it and downloads the rows, using nothing but the Python
standard library.

    >>> from local_business_leads import LeadsClient
    >>> client = LeadsClient()                      # reads APIFY_TOKEN
    >>> result = client.run({"category": "dentist", "location": "Austin, TX", "maxItems": 25})
    >>> result.status, len(result.items)
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from ._version import __version__

#: The Actor this client runs, in the ``username~actor-name`` form the API expects.
ACTOR_ID = "flash_scraper~local-business-leads"
#: Its Apify Store page (README, input schema, pricing).
ACTOR_URL = "https://apify.com/flash_scraper/local-business-leads"
DEFAULT_API_BASE_URL = "https://api.apify.com"
#: Run statuses after which a run never changes again.
TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"})
#: Output views defined in the Actor's dataset schema (pass one as ``view=`` to get only its columns).
DATASET_VIEWS = ("overview", "email_ready", "business_details", "web_agency", "map_source", "all_columns")
USER_AGENT = "local-business-leads-scraper/" + __version__

_RETRY_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_LONG_POLL_SECS = 60  # the API's ceiling for waitForFinish


class ApifyError(RuntimeError):
    """An Apify API call failed. ``status`` is the HTTP status when there was one."""

    def __init__(self, message: str, *, status: Optional[int] = None, error_type: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.error_type = error_type


class RunNotFinished(ApifyError):
    """The run was still going when ``max_wait_secs`` ran out. It keeps running on Apify."""

    def __init__(self, message: str, run: Dict[str, Any]):
        super().__init__(message)
        self.run = run


@dataclass
class RunResult:
    """A finished Actor run and the rows (leads) its default dataset holds."""

    run: Dict[str, Any]
    items: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def run_id(self) -> Optional[str]:
        return self.run.get("id")

    @property
    def status(self) -> Optional[str]:
        return self.run.get("status")

    @property
    def status_message(self) -> Optional[str]:
        """The Actor's own one-line summary, e.g. why fewer rows than ``maxItems`` came back."""
        return self.run.get("statusMessage")

    @property
    def dataset_id(self) -> Optional[str]:
        return self.run.get("defaultDatasetId")

    @property
    def succeeded(self) -> bool:
        return self.status == "SUCCEEDED"


def normalize_actor_id(actor_id: str) -> str:
    """Return the API form of an Actor id: ``flash_scraper/local-business-leads`` -> ``flash_scraper~local-business-leads``."""
    actor_id = (actor_id or "").strip()
    if not actor_id:
        raise ValueError("the Actor id is empty")
    return actor_id.replace("/", "~")


def build_input(
    category: Union[str, Sequence[str], None] = None,
    location: Union[str, Sequence[str], None] = None,
    *,
    max_items: Optional[int] = None,
    **fields: Any,
) -> Dict[str, Any]:
    """Build an input object for the Actor.

    ``category`` and ``location`` take a string or a list of strings; a list of two or more
    becomes the Actor's ``categories`` / ``locations`` field (every category is searched in
    every location). Any other keyword argument is copied unchanged, so pass Actor fields by
    their own names, e.g. ``build_input("dentist", "Austin, TX", max_items=50, onlyWithEmail=True)``.
    """
    run_input: Dict[str, Any] = {}
    for single, plural, value in (("category", "categories", category), ("location", "locations", location)):
        values = _as_list(value)
        if len(values) == 1:
            run_input[single] = values[0]
        elif values:
            run_input[plural] = values
    if max_items is not None:
        run_input["maxItems"] = int(max_items)
    run_input.update(fields)
    return run_input


class LeadsClient:
    """Start Local Business Leads runs in your Apify account and read their rows.

    ``token`` defaults to the ``APIFY_TOKEN`` environment variable. The token is only ever
    sent in the ``Authorization`` header, never in a URL, and is not part of ``repr()``.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        actor_id: str = ACTOR_ID,
        api_base_url: Optional[str] = None,
        http_timeout: float = 90.0,
        max_retries: int = 3,
        page_size: int = 1000,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if token is None:
            token = os.environ.get("APIFY_TOKEN", "")
        token = token.strip()
        if not token:
            raise ApifyError(
                "No Apify API token. Set the APIFY_TOKEN environment variable to your own token "
                "(Apify Console > Settings > API & Integrations)."
            )
        self._token = token
        self.actor_id = normalize_actor_id(actor_id)
        base = api_base_url or os.environ.get("APIFY_API_BASE_URL") or DEFAULT_API_BASE_URL
        self.api_base_url = base.rstrip("/")
        self.http_timeout = http_timeout
        self.max_retries = max(0, int(max_retries))
        self.page_size = max(1, int(page_size))
        self._sleep = sleep
        self._clock = clock

    def __repr__(self) -> str:
        return f"LeadsClient(actor_id={self.actor_id!r}, api_base_url={self.api_base_url!r})"

    # ------------------------------------------------------------------ runs

    def start_run(
        self,
        run_input: Mapping[str, Any],
        *,
        timeout_secs: Optional[int] = None,
        memory_mbytes: Optional[int] = None,
        max_total_charge_usd: Optional[float] = None,
        build: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start a run and return the run object right away (status ``READY`` or ``RUNNING``).

        ``max_total_charge_usd`` caps what the run may charge your account. A start request is
        never retried, so a network error here can never start two runs.
        """
        params = {
            "timeout": timeout_secs,
            "memory": memory_mbytes,
            "maxTotalChargeUsd": max_total_charge_usd,
            "build": build,
        }
        payload, _ = self._request(
            "POST", f"actors/{_quote(self.actor_id)}/runs", params=params, body=dict(run_input), retry=False
        )
        return _data(payload, "start the run")

    def get_run(self, run_id: str, *, wait_secs: int = 0) -> Dict[str, Any]:
        """Read a run object. ``wait_secs`` (max 60) lets the API hold the reply until the run ends."""
        params = {"waitForFinish": int(wait_secs)} if wait_secs else None
        payload, _ = self._request("GET", f"actor-runs/{_quote(run_id)}", params=params, retry=True)
        return _data(payload, "read the run")

    def wait_for_run(
        self,
        run_id: str,
        *,
        max_wait_secs: Optional[float] = None,
        on_poll: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """Block until the run reaches a terminal status and return the final run object.

        Raises :class:`RunNotFinished` once ``max_wait_secs`` has passed; the run itself keeps
        going on Apify and can be read later with :meth:`fetch_run`.
        """
        started = self._clock()
        while True:
            wait = _MAX_LONG_POLL_SECS
            if max_wait_secs is not None:
                remaining = max_wait_secs - (self._clock() - started)
                wait = max(1, min(wait, int(remaining)))
            asked_at = self._clock()
            run = self.get_run(run_id, wait_secs=wait)
            if on_poll is not None:
                on_poll(run)
            if run.get("status") in TERMINAL_STATUSES:
                return run
            elapsed = self._clock() - started
            if max_wait_secs is not None and elapsed >= max_wait_secs:
                raise RunNotFinished(
                    f"Run {run_id} is still {run.get('status')} after {int(elapsed)} s. "
                    "It keeps running in your Apify account; read it later by its run id.",
                    run,
                )
            if self._clock() - asked_at < 1.0:  # the server did not hold the request: do not hammer it
                self._sleep(2.0)

    def run(
        self,
        run_input: Mapping[str, Any],
        *,
        timeout_secs: Optional[int] = None,
        memory_mbytes: Optional[int] = None,
        max_total_charge_usd: Optional[float] = None,
        view: Optional[str] = None,
        max_wait_secs: Optional[float] = None,
        on_start: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_poll: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> RunResult:
        """Start a run, wait for it to finish and return its run object plus every row.

        Rows are read even when the run did not succeed, because a run that failed or timed
        out late can still have delivered (and billed) rows; check ``RunResult.succeeded``.
        """
        run = self.start_run(
            run_input,
            timeout_secs=timeout_secs,
            memory_mbytes=memory_mbytes,
            max_total_charge_usd=max_total_charge_usd,
        )
        if on_start is not None:
            on_start(run)
        if run.get("status") not in TERMINAL_STATUSES:
            run = self.wait_for_run(run["id"], max_wait_secs=max_wait_secs, on_poll=on_poll)
        return RunResult(run=run, items=self._items_of(run, view))

    def fetch_run(self, run_id: str, *, view: Optional[str] = None) -> RunResult:
        """Read a run that already exists (no new run is started) together with its rows."""
        run = self.get_run(run_id)
        return RunResult(run=run, items=self._items_of(run, view))

    # -------------------------------------------------------------- datasets

    def iter_items(self, dataset_id: str, *, view: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """Yield every row of a dataset, ``page_size`` rows per request. ``view`` is one of :data:`DATASET_VIEWS`."""
        if view is not None and view not in DATASET_VIEWS:
            raise ValueError(f"unknown view {view!r}; choose one of {', '.join(DATASET_VIEWS)}")
        page_size = self.page_size
        offset = 0
        while True:
            params = {"format": "json", "clean": True, "offset": offset, "limit": page_size, "view": view}
            payload, headers = self._request("GET", f"datasets/{_quote(dataset_id)}/items", params=params, retry=True)
            page = payload if payload is not None else []
            if not isinstance(page, list):
                raise ApifyError("Apify returned an unexpected dataset response (expected a JSON array)")
            if not page:
                return
            for item in page:
                yield item
            offset += len(page)  # the Actor pushes no empty rows, so ``clean`` skips none
            # A full page always asks for the next one: X-Apify-Pagination-Total is the dataset's item
            # count, which can lag behind rows pushed just before the run ended. A short page ends the
            # read unless that total says more rows exist.
            total = _int_or_none(headers.get("x-apify-pagination-total"))
            if len(page) < page_size and (total is None or offset >= total):
                return

    def get_items(self, dataset_id: str, *, view: Optional[str] = None) -> List[Dict[str, Any]]:
        """All rows of a dataset as a list."""
        return list(self.iter_items(dataset_id, view=view))

    def _items_of(self, run: Mapping[str, Any], view: Optional[str]) -> List[Dict[str, Any]]:
        dataset_id = run.get("defaultDatasetId")
        return self.get_items(dataset_id, view=view) if dataset_id else []

    # ------------------------------------------------------------------ HTTP

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Optional[Any] = None,
        retry: bool = False,
    ) -> Tuple[Any, Dict[str, str]]:
        url = f"{self.api_base_url}/v2/{path}"
        query = urllib.parse.urlencode({k: _param(v) for k, v in (params or {}).items() if v is not None})
        if query:
            url = f"{url}?{query}"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        attempts = 1 + (self.max_retries if retry else 0)
        for attempt in range(attempts):
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.http_timeout) as response:
                    raw = response.read()
                    response_headers = {k.lower(): v for k, v in response.headers.items()}
                break
            except urllib.error.HTTPError as exc:
                error_body = exc.read()
                exc.close()
                if exc.code in _RETRY_HTTP_STATUSES and attempt < attempts - 1:
                    self._sleep(_backoff(attempt))
                    continue
                raise _api_error(exc.code, error_body, method, path) from None
            except (OSError, http.client.HTTPException) as exc:  # DNS, refused, reset, timeout, truncated reply
                if attempt < attempts - 1:
                    self._sleep(_backoff(attempt))
                    continue
                raise ApifyError(f"Apify API {method} /v2/{path}: network error ({_reason(exc)})") from None

        if not raw.strip():
            return None, response_headers
        try:
            return json.loads(raw.decode("utf-8")), response_headers
        except ValueError:
            raise ApifyError(f"Apify API {method} /v2/{path}: the reply was not JSON") from None


# ---------------------------------------------------------------- helpers


def _as_list(value: Union[str, Sequence[str], None]) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [v.strip() for v in value if v and v.strip()]


def _quote(segment: str) -> str:
    return urllib.parse.quote(str(segment), safe="~")


def _param(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def _int_or_none(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _backoff(attempt: int) -> float:
    return float(min(2 ** (attempt + 1), 30))


def _reason(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) or exc
    return f"{type(exc).__name__}: {reason}"


def _data(payload: Any, action: str) -> Dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    raise ApifyError(f"Could not {action}: Apify returned an unexpected response")


def _api_error(status: int, raw: bytes, method: str, path: str) -> ApifyError:
    error_type = message = None
    try:
        error = json.loads(raw.decode("utf-8")).get("error") or {}
        error_type, message = error.get("type"), error.get("message")
    except Exception:  # not JSON: keep the HTTP status only
        pass
    text = f"Apify API {method} /v2/{path} failed with HTTP {status}"
    if message:
        text += f": {message}"
    if status == 401:
        text += " (check that APIFY_TOKEN holds your own, current Apify API token)"
    return ApifyError(text, status=status, error_type=error_type)
