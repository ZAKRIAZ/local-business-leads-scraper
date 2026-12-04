"""The CLI, run the way a user runs it: ``python -m local_business_leads`` in a child process."""

import csv
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from fake_apify import ACTOR_PATH, FakeApify, dataset_pages, run_object

REPO = pathlib.Path(__file__).resolve().parent.parent
TOKEN = "cli-test-token-456"
ROWS = [
    {"name": "Café One", "email": "info@cafe-one.example", "has_email": True, "phones": ["+1 512 555 0100"],
     "score_breakdown": {"email": 40}, "lead_score": 90},
    {"name": "Second Shop", "email": None, "has_email": False, "phones": [], "score_breakdown": {}, "lead_score": 35},
]


def cli(*args, token=TOKEN, api=None, cwd=REPO, stdout_encoding=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("APIFY_")}
    env["PYTHONPATH"] = str(REPO)
    if token is not None:
        env["APIFY_TOKEN"] = token
    if api is not None:
        env["APIFY_API_BASE_URL"] = api
    if stdout_encoding is not None:  # then stdout comes back as bytes
        env["PYTHONIOENCODING"] = stdout_encoding
    return subprocess.run([sys.executable, "-m", "local_business_leads", *args], cwd=cwd, env=env,
                          capture_output=True, text=stdout_encoding is None, timeout=60)


def succeeded_run(fake, rows=ROWS, message="Done - 2 leads delivered"):
    fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object(status="RUNNING")}, {}))
    fake.add("GET", "/v2/actor-runs/run1", (200, {"data": run_object(status="SUCCEEDED", status_message=message)}, {}))
    fake.add("GET", "/v2/datasets/ds1/items", dataset_pages(rows))


class HelpAndDryRunTest(unittest.TestCase):
    def test_help(self):
        done = cli("--help", token=None)
        self.assertEqual(done.returncode, 0)
        self.assertIn("APIFY_TOKEN", done.stdout)
        self.assertIn("flash_scraper/local-business-leads", done.stdout)
        self.assertIn("--only-with-email", done.stdout)

    def test_dry_run_prints_the_input_and_needs_no_token(self):
        done = cli("-c", "dentist", "-l", "Austin, TX", "--only-with-email", "--dry-run", token=None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout),
                         {"category": "dentist", "location": "Austin, TX", "onlyWithEmail": True, "maxItems": 25})

    def test_repeated_flags_become_lists_and_win_over_input_json(self):
        extra = json.dumps({"categories": ["gym"], "maxItems": 300, "maxScore": 45})
        done = cli("-c", "hair salon", "-c", "barber", "-l", "Miami, FL", "--input", extra, "--dry-run", token=None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"maxItems": 300, "maxScore": 45, "location": "Miami, FL",
                                                   "categories": ["hair salon", "barber"]})

    def test_input_file_and_website_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "input.json")
            path.write_text(json.dumps({"verifyEmails": True}), encoding="utf-8")
            done = cli("-w", "example.com", "-w", "example.org", "--input", f"@{path}", "--dry-run", token=None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout),
                         {"verifyEmails": True, "websiteList": ["example.com", "example.org"], "maxItems": 2})

    def test_a_search_needs_a_category_and_a_location(self):
        self.assertEqual(cli("-l", "Austin, TX", "--dry-run", token=None).returncode, 2)
        done = cli("-c", "dentist", "--dry-run", token=None)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--location", done.stderr)

    def test_bad_values_are_rejected(self):
        self.assertEqual(cli("-c", "x", "-l", "y", "-n", "0", "--dry-run", token=None).returncode, 2)
        self.assertEqual(cli("-c", "x", "-l", "y", "-n", "10001", "--dry-run", token=None).returncode, 2)
        self.assertEqual(cli("-c", "x", "-l", "y", "--input", "[1]", "--dry-run", token=None).returncode, 2)
        self.assertEqual(cli("--from-run", "abc", "-c", "dentist", token=None).returncode, 2)

    def test_no_token_is_a_clear_error(self):
        done = cli("-c", "dentist", "-l", "Austin, TX", token=None)
        self.assertEqual(done.returncode, 2)
        self.assertIn("APIFY_TOKEN", done.stderr)

    def test_usage_names_the_command_that_was_typed(self):
        from local_business_leads import cli as cli_module

        with mock.patch.object(sys, "argv", ["/usr/local/bin/local-business-leads"]):
            self.assertEqual(cli_module.build_parser().prog, "local-business-leads")
        with mock.patch.object(sys, "argv", [str(REPO / "local_business_leads" / "__main__.py")]):
            self.assertEqual(cli_module.build_parser().prog, "python -m local_business_leads")


class RunTest(unittest.TestCase):
    def test_csv_end_to_end(self):
        with FakeApify() as fake, tempfile.TemporaryDirectory() as tmp:
            succeeded_run(fake)
            out = pathlib.Path(tmp, "leads.csv")
            done = cli("-c", "dentist", "-l", "Austin, TX", "-n", "2", "--max-charge-usd", "0.5", "-o", str(out),
                       api=fake.url)
            with open(out, encoding="utf-8-sig", newline="") as handle:
                table = list(csv.reader(handle))
        self.assertEqual(done.returncode, 0, done.stderr)
        start = fake.calls("POST", f"{ACTOR_PATH}/runs")[0]
        self.assertEqual(start.body, {"category": "dentist", "location": "Austin, TX", "maxItems": 2})
        self.assertEqual(start.query, {"maxTotalChargeUsd": "0.5"})
        self.assertEqual(start.headers["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(table[0], ["name", "email", "has_email", "phones", "score_breakdown", "lead_score"])
        self.assertEqual(table[1], ["Café One", "info@cafe-one.example", "true", '["+1 512 555 0100"]',
                                    '{"email": 40}', "90"])
        self.assertEqual(table[2], ["Second Shop", "", "false", "[]", "{}", "35"])
        self.assertIn("SUCCEEDED: 2 leads", done.stderr)
        self.assertIn("Done - 2 leads delivered", done.stderr)
        self.assertNotIn(TOKEN, done.stderr + done.stdout)

    def test_json_to_stdout(self):
        with FakeApify() as fake:
            succeeded_run(fake)
            done = cli("-c", "dentist", "-l", "Austin, TX", "-q", api=fake.url)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), ROWS)
        self.assertEqual(done.stderr, "")

    def test_failed_run_exits_1_but_keeps_its_rows(self):
        with FakeApify() as fake, tempfile.TemporaryDirectory() as tmp:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object()}, {}))
            fake.add("GET", "/v2/actor-runs/run1", (200, {"data": run_object(status="FAILED")}, {}))
            fake.add("GET", "/v2/datasets/ds1/items", dataset_pages(ROWS[:1]))
            out = pathlib.Path(tmp, "leads.jsonl")
            done = cli("-c", "dentist", "-l", "Austin, TX", "-o", str(out), api=fake.url)
            lines = out.read_text(encoding="utf-8").splitlines()
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAILED", done.stderr)
        self.assertEqual([json.loads(line) for line in lines], ROWS[:1])

    def test_api_error_exits_1(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (401, {"error": {"message": "token is not valid"}}, {}))
            done = cli("-c", "dentist", "-l", "Austin, TX", api=fake.url)
        self.assertEqual(done.returncode, 1)
        self.assertIn("token is not valid", done.stderr)

    def test_from_run_downloads_without_starting_a_run(self):
        with FakeApify() as fake:
            fake.add("GET", "/v2/actor-runs/old1", (200, {"data": run_object("old1", "SUCCEEDED", "ds9")}, {}))
            fake.add("GET", "/v2/datasets/ds9/items", dataset_pages(ROWS))
            done = cli("--from-run", "old1", "--format", "jsonl", "--view", "email_ready", api=fake.url)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([json.loads(line) for line in done.stdout.splitlines()], ROWS)
        self.assertEqual(fake.calls("POST", f"{ACTOR_PATH}/runs"), [])
        self.assertEqual(fake.calls("GET", "/v2/datasets/ds9/items")[0].query["view"], "email_ready")

    def test_from_run_of_an_unfinished_run_writes_rows_so_far_and_exits_3(self):
        with FakeApify() as fake:
            fake.add("GET", "/v2/actor-runs/live1", (200, {"data": run_object("live1", "RUNNING", "ds7")}, {}))
            fake.add("GET", "/v2/datasets/ds7/items", dataset_pages(ROWS[:1]))
            done = cli("--from-run", "live1", api=fake.url)
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertEqual(json.loads(done.stdout), ROWS[:1])
        self.assertIn("still RUNNING", done.stderr)
        self.assertIn("--from-run live1", done.stderr)
        self.assertEqual(fake.calls("POST", f"{ACTOR_PATH}/runs"), [])


class LegacyCodePageTest(unittest.TestCase):
    """On Windows with Python 3.14 or older, a redirected stdout uses a code page such as cp1252.

    Rows still reach it as UTF-8: no crash on an emoji (after the run was billed), and no dash or
    accent written as a byte that is not UTF-8.
    """

    ROWS = [dict(ROWS[0], name="Home – Canvas Dental 🦷"), ROWS[1]]

    def test_json_rows(self):
        with FakeApify() as fake:
            succeeded_run(fake, rows=self.ROWS)
            done = cli("-c", "dentist", "-l", "Austin, TX", "-q", api=fake.url, stdout_encoding="cp1252")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.decode("utf-8")), self.ROWS)

    def test_csv_rows(self):
        with FakeApify() as fake:
            succeeded_run(fake, rows=self.ROWS)
            done = cli("-c", "dentist", "-l", "Austin, TX", "-f", "csv", "-q", api=fake.url,
                       stdout_encoding="cp1252")
        self.assertEqual(done.returncode, 0, done.stderr)
        table = list(csv.reader(done.stdout.decode("utf-8").splitlines()))
        self.assertEqual([row[0] for row in table], ["name", "Home – Canvas Dental 🦷", "Second Shop"])

    def test_dry_run_input(self):
        done = cli("-c", "café ☕", "-l", "Łódź, Poland", "--dry-run", token=None, stdout_encoding="cp1252")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.decode("utf-8")),
                         {"category": "café ☕", "location": "Łódź, Poland", "maxItems": 25})


if __name__ == "__main__":
    unittest.main()
