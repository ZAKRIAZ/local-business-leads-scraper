"""Command line for the Local Business Leads Actor: ``python -m local_business_leads --help``."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, TextIO

from ._version import __version__
from .client import ACTOR_ID, ACTOR_URL, DATASET_VIEWS, TERMINAL_STATUSES, ApifyError, LeadsClient, RunNotFinished

#: maxItems sent when you give none (the Actor's own API default is 100; its Console form starts at 25).
DEFAULT_MAX_ITEMS = 25
MAX_ITEMS_LIMIT = 10_000

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_STILL_RUNNING = 3

_CATEGORY_KEYS = ("category", "categories", "categorySelect")
_LOCATION_KEYS = ("location", "locations", "citySelect", "searchRadiusKm")
_OWN_LIST_KEYS = ("websiteList", "startUrls")

#: (flag, Actor input field, help). Each flag only ever sends ``true``; leave it out to keep the Actor's default.
TOGGLES = (
    ("--only-with-email", "onlyWithEmail", "deliver and bill only businesses with an email found"),
    ("--only-verified-email", "onlyVerifiedEmail", "only rows whose email graded deliverable or risky"),
    ("--only-with-website", "onlyWithWebsite", "only businesses that list a website"),
    ("--require-phone", "requirePhone", "only businesses with a phone number"),
    ("--skip-closed", "skipClosed", "drop places mapped as closed"),
    ("--expand-nearby", "expandNearby", "widen the search around the city when it runs out"),
    ("--exclude-chains", "excludeChains", "drop chain outlets (OpenStreetMap brand tag)"),
    ("--only-new", "onlyNewBusinesses", "for schedules: skip businesses earlier runs of this search delivered"),
)

DESCRIPTION = f"""\
Local business leads by category and city: name, address, phone, website, social
profiles, an MX-checked email where the business's own site publishes one, and a
0-100 lead score.

This runs the Local Business Leads Actor ({ACTOR_ID.replace("~", "/")}) on Apify, in YOUR
Apify account: set the APIFY_TOKEN environment variable to your own API token. Apify bills
that account per lead delivered, plus a small start fee per run. Pricing: {ACTOR_URL}/pricing"""

EPILOG = f"""\
examples:
  export APIFY_TOKEN=...      # Apify Console > Settings > API & Integrations
  python -m local_business_leads -c dentist -l "Austin, TX" -n 25 --only-with-email -o leads.csv
  python -m local_business_leads -c "hair salon" -c barber -l "Miami, FL" --only-with-website
  python -m local_business_leads --website example.com --website example.org -o enriched.json
  python -m local_business_leads -c dentist -l "Austin, TX" --dry-run   # print the input, send nothing
  python -m local_business_leads --from-run RUN_ID -o leads.csv           # download a finished run again

any other Actor field goes in --input, e.g. --input '{{"maxScore": 45, "excludeKeywords": ["Aspen Dental"]}}'
or --input @input.json; every field: {ACTOR_URL}/input-schema

exit codes: 0 run succeeded (also when it found 0 leads), 1 run failed, aborted or timed out, or an
            API error, 2 bad arguments or no token, 3 run still going (--wait-secs ran out, or
            --from-run of a run that has not finished; the rows delivered so far are written)"""


def _prog() -> str:
    """``local-business-leads`` when started as the installed command, else the ``python -m`` form."""
    name = os.path.basename(sys.argv[0] or "")
    return "local-business-leads" if name.startswith("local-business-leads") else "python -m local_business_leads"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=_prog(),
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    search = parser.add_argument_group("what to search")
    search.add_argument("-c", "--category", action="append", metavar="TEXT",
                        help="business type in plain English, e.g. dentist, 'hair salon' (repeat for several)")
    search.add_argument("-l", "--location", action="append", metavar="TEXT",
                        help="city with region or country, e.g. 'Austin, TX', 'Lyon, France' (repeat for several)")
    search.add_argument("-n", "--max-items", type=_max_items, metavar="N",
                        help=f"most leads to deliver and bill, 1-{MAX_ITEMS_LIMIT:,} (default {DEFAULT_MAX_ITEMS}, "
                             "or one per --website)")
    search.add_argument("-w", "--website", action="append", metavar="DOMAIN",
                        help="enrich your own list instead of searching the map (repeat; sends websiteList)")
    search.add_argument("--input", metavar="JSON",
                        help="extra Actor input as a JSON object, or @file.json; the flags above win")

    filters = parser.add_argument_group("filters (they run before a lead is billed)")
    for flag, field, text in TOGGLES:
        filters.add_argument(flag, dest=field, action="store_const", const=True, default=None, help=text)

    output = parser.add_argument_group("output")
    output.add_argument("-f", "--format", choices=("json", "jsonl", "csv"),
                        help="output format (default: from the --output extension, else json)")
    output.add_argument("-o", "--output", metavar="PATH", help="write the leads to this file instead of stdout")
    output.add_argument("--view", choices=DATASET_VIEWS,
                        help="download only the columns of one of the Actor's output views")
    output.add_argument("-q", "--quiet", action="store_true", help="no progress notes on stderr")

    run = parser.add_argument_group("run options")
    run.add_argument("--max-charge-usd", type=_positive_float, metavar="USD",
                     help="the most this run may charge your Apify account (sends maxTotalChargeUsd)")
    run.add_argument("--timeout-secs", type=_positive_int, metavar="SECS",
                     help="run timeout (default: the Actor's own setting)")
    run.add_argument("--memory-mb", type=_positive_int, metavar="MB",
                     help="run memory in MB, a power of 2 (default: the Actor's own setting)")
    run.add_argument("--wait-secs", type=_positive_int, metavar="SECS",
                     help="stop waiting after this long; the run keeps going on Apify (exit code 3)")
    run.add_argument("--from-run", metavar="RUN_ID",
                     help="download the leads of a run that already finished; starts no new run")
    run.add_argument("--actor", default=ACTOR_ID, metavar="ID",
                     help="Actor to run (default: %(default)s)")
    run.add_argument("--dry-run", action="store_true",
                     help="print the input that would be sent and exit; needs no token")
    return parser


def assemble_input(args: argparse.Namespace) -> Dict[str, Any]:
    """Turn parsed arguments into the Actor input object. Raises ValueError on an incomplete search."""
    run_input: Dict[str, Any] = _load_json_object(args.input) if args.input else {}

    for flag_values, single, plural, also_drop in (
        (args.category, "category", "categories", "categorySelect"),
        (args.location, "location", "locations", "citySelect"),
    ):
        values = [v.strip() for v in (flag_values or []) if v and v.strip()]
        if not values:
            continue
        for key in (single, plural, also_drop):  # what you typed on the command line is what runs
            run_input.pop(key, None)
        if len(values) == 1:
            run_input[single] = values[0]
        else:
            run_input[plural] = values

    if args.website:
        run_input["websiteList"] = [w.strip() for w in args.website if w and w.strip()]

    for _flag, field, _text in TOGGLES:
        if getattr(args, field):
            run_input[field] = True

    own_list = [w for key in _OWN_LIST_KEYS for w in (run_input.get(key) or [])]
    if args.max_items is not None:
        run_input["maxItems"] = args.max_items
    elif "maxItems" not in run_input:
        run_input["maxItems"] = min(len(own_list), MAX_ITEMS_LIMIT) if own_list else DEFAULT_MAX_ITEMS

    if not own_list:
        if not any(run_input.get(key) for key in _CATEGORY_KEYS):
            raise ValueError("give a --category (or --website DOMAIN to enrich your own list)")
        if not any(run_input.get(key) for key in _LOCATION_KEYS):
            raise ValueError("give a --location such as 'Austin, TX' (or a radius search in --input)")
    return run_input


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    run_input: Dict[str, Any] = {}
    if args.from_run:
        if args.dry_run:
            parser.error("--dry-run cannot be combined with --from-run")
        search_given = [args.category, args.location, args.website, args.input, args.max_items]
        search_given += [getattr(args, field) for _flag, field, _text in TOGGLES]
        run_options = [args.max_charge_usd, args.timeout_secs, args.memory_mb, args.wait_secs]
        if any(value is not None for value in search_given + run_options):
            parser.error("--from-run downloads a run that already exists; drop the search and run options")
    else:
        try:
            run_input = assemble_input(args)
        except ValueError as exc:
            parser.error(str(exc))
        if args.dry_run:
            prefer_utf8(sys.stdout)
            print(json.dumps(run_input, indent=2, ensure_ascii=False))
            _note(args, f"dry run: nothing was sent; this input would run {args.actor.replace('~', '/')}")
            return EXIT_OK

    fmt = args.format or _format_from_path(args.output) or "json"
    try:
        client = LeadsClient(actor_id=args.actor)
    except ApifyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    started: Dict[str, Any] = {}
    last_message: List[Optional[str]] = [None]

    def on_start(run: Dict[str, Any]) -> None:
        started.update(run)
        _note(args, f"started run {run.get('id')} of {client.actor_id.replace('~', '/')} in your Apify account")

    def on_poll(run: Dict[str, Any]) -> None:
        message = run.get("statusMessage")
        if message and message != last_message[0]:
            last_message[0] = message
            _note(args, f"  {run.get('status')}: {message}")

    try:
        if args.from_run:
            result = client.fetch_run(args.from_run, view=args.view)
        else:
            result = client.run(
                run_input,
                timeout_secs=args.timeout_secs,
                memory_mbytes=args.memory_mb,
                max_total_charge_usd=args.max_charge_usd,
                view=args.view,
                max_wait_secs=args.wait_secs,
                on_start=on_start,
                on_poll=on_poll,
            )
    except RunNotFinished as exc:
        print(f"{exc} Download it later with: {parser.prog} --from-run {exc.run.get('id')}",
              file=sys.stderr)
        return EXIT_STILL_RUNNING
    except ApifyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        if started.get("id"):
            print(f"\ninterrupted: run {started['id']} keeps going in your Apify account "
                  f"(download it later with --from-run {started['id']})", file=sys.stderr)
            return 130
        raise

    write_rows(result.items, fmt, args.output)
    noun = "lead" if len(result.items) == 1 else "leads"
    _note(args, f"run {result.run_id} {result.status}: {len(result.items)} {noun}")
    if result.status_message and result.status_message != last_message[0]:
        _note(args, f"Actor's summary: {result.status_message}")
    if args.output:
        _note(args, f"wrote {len(result.items)} {noun} to {args.output}")
    if not result.succeeded:
        if result.status not in TERMINAL_STATUSES:  # --from-run of a run that is still going
            print(f"run {result.run_id} is still {result.status}; the rows it delivered so far were written. "
                  f"Download it again when it ends: {parser.prog} --from-run {result.run_id}",
                  file=sys.stderr)
            return EXIT_STILL_RUNNING
        print(f"error: the run ended {result.status}; any rows it delivered were still written", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


# ------------------------------------------------------------------ output


def write_rows(items: List[Dict[str, Any]], fmt: str, path: Optional[str]) -> None:
    if not path:
        prefer_utf8(sys.stdout)
        _write(items, fmt, sys.stdout)
        return
    if fmt == "csv":  # utf-8-sig: Excel then reads accented business names correctly
        with open(path, "w", encoding="utf-8-sig", newline="") as handle:
            _write(items, fmt, handle)
    else:
        with open(path, "w", encoding="utf-8") as handle:
            _write(items, fmt, handle)


def prefer_utf8(stream: TextIO) -> None:
    """Switch a real text stream (stdout) to UTF-8 before rows are written to it.

    Business names carry characters such as "–" and accents, and on Windows (Python 3.14 or older) a
    redirected stdout defaults to a legacy code page such as cp1252: that text would then not be valid
    UTF-8, and an emoji would crash the command after the run was billed.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
    if reconfigure is not None and encoding != "utf8":
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):  # pragma: no cover - a stream that cannot switch keeps its own
            pass


def _write(items: List[Dict[str, Any]], fmt: str, handle: TextIO) -> None:
    if fmt == "json":
        json.dump(items, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    elif fmt == "jsonl":
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    elif fmt == "csv":
        columns = _columns(items)
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for item in items:
            writer.writerow([_csv_cell(item.get(column)) for column in columns])
    else:  # pragma: no cover - argparse restricts the choices
        raise ValueError(f"unknown format {fmt!r}")


def _columns(items: Iterable[Dict[str, Any]]) -> List[str]:
    seen: Dict[str, None] = {}
    for item in items:
        for key in item:
            seen.setdefault(key, None)
    return list(seen)


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


# ----------------------------------------------------------------- helpers


def _note(args: argparse.Namespace, text: str) -> None:
    if not args.quiet:
        print(text, file=sys.stderr)


def _format_from_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    lowered = path.lower()
    if lowered.endswith(".csv"):
        return "csv"
    if lowered.endswith((".jsonl", ".ndjson")):
        return "jsonl"
    if lowered.endswith(".json"):
        return "json"
    return None


def _load_json_object(text: str) -> Dict[str, Any]:
    source = "--input"
    if text.startswith("@"):
        source = text[1:]
        try:
            with open(source, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            raise ValueError(f"cannot read {source}: {exc.strerror}") from None
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{source} is not valid JSON ({exc})") from None
    if not isinstance(value, dict):
        raise ValueError(f"{source} must be a JSON object such as {{\"maxScore\": 45}}")
    return value


def _max_items(text: str) -> int:
    value = _positive_int(text)
    if value > MAX_ITEMS_LIMIT:
        raise argparse.ArgumentTypeError(f"the Actor delivers at most {MAX_ITEMS_LIMIT:,} leads per run")
    return value


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not value > 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return value
