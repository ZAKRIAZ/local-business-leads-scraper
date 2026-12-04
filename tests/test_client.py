import os
import unittest
from unittest import mock

from fake_apify import ACTOR_PATH, FakeApify, dataset_pages, run_object

from local_business_leads import (
    ACTOR_ID,
    ApifyError,
    LeadsClient,
    RunNotFinished,
    build_input,
    normalize_actor_id,
)

TOKEN = "test-token-123"
ROWS = [{"name": f"Business {i}", "email": None, "lead_score": 50 + i} for i in range(5)]


class FakeClock:
    """Time that only moves when the client sleeps or the test advances it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(fake: FakeApify, **kwargs) -> LeadsClient:
    clock = kwargs.pop("clock", FakeClock())
    return LeadsClient(TOKEN, api_base_url=fake.url, sleep=clock.sleep, clock=clock, **kwargs)


class StartRunTest(unittest.TestCase):
    def test_posts_the_input_with_the_token_in_the_header_only(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object()}, {}))
            client = make_client(fake)
            run = client.start_run({"category": "dentist", "location": "Austin, TX", "maxItems": 5},
                                   timeout_secs=280, memory_mbytes=512, max_total_charge_usd=0.25)

        self.assertEqual(run["id"], "run1")
        (request,) = fake.calls("POST", f"{ACTOR_PATH}/runs")
        self.assertEqual(request.body, {"category": "dentist", "location": "Austin, TX", "maxItems": 5})
        self.assertEqual(request.headers["authorization"], f"Bearer {TOKEN}")
        self.assertTrue(request.headers["content-type"].startswith("application/json"))
        self.assertEqual(request.query, {"timeout": "280", "memory": "512", "maxTotalChargeUsd": "0.25"})
        for recorded in fake.requests:
            self.assertNotIn(TOKEN, recorded.path)
            self.assertNotIn(TOKEN, str(recorded.query))

    def test_small_charge_caps_are_sent_as_plain_decimals(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object()}, {}))
            make_client(fake).start_run({"category": "cafe", "location": "Paris"}, max_total_charge_usd=0.00005)
        self.assertEqual(fake.requests[0].query["maxTotalChargeUsd"], "0.00005")

    def test_a_failed_start_is_never_retried(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs",
                     (503, {"error": {"type": "server-error", "message": "try again"}}, {}))
            client = make_client(fake)
            with self.assertRaises(ApifyError) as caught:
                client.start_run({"category": "dentist", "location": "Austin, TX"})
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(len(fake.calls("POST", f"{ACTOR_PATH}/runs")), 1)

    def test_bad_token_error_names_the_variable(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (401, {"error": {
                "type": "user-or-token-not-found",
                "message": "User was not found or authentication token is not valid"}}, {}))
            with self.assertRaises(ApifyError) as caught:
                make_client(fake).start_run({"category": "dentist", "location": "Austin, TX"})
        error = caught.exception
        self.assertEqual(error.status, 401)
        self.assertEqual(error.error_type, "user-or-token-not-found")
        self.assertIn("authentication token is not valid", str(error))
        self.assertIn("APIFY_TOKEN", str(error))
        self.assertNotIn(TOKEN, str(error))


class RunTest(unittest.TestCase):
    def test_waits_for_the_run_then_reads_every_page(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object(status="READY")}, {}))
            fake.add("GET", "/v2/actor-runs/run1",
                     (200, {"data": run_object(status="RUNNING", status_message="Crawling 5 websites")}, {}),
                     (200, {"data": run_object(status="SUCCEEDED", status_message="Done - 5 leads")}, {}))
            fake.add("GET", "/v2/datasets/ds1/items", dataset_pages(ROWS))
            polls = []
            result = make_client(fake, page_size=2).run({"category": "dentist", "location": "Austin, TX",
                                                         "maxItems": 5}, on_poll=polls.append)

        self.assertTrue(result.succeeded)
        self.assertEqual(result.status_message, "Done - 5 leads")
        self.assertEqual(result.items, ROWS)
        self.assertEqual([p["status"] for p in polls], ["RUNNING", "SUCCEEDED"])
        for poll in fake.calls("GET", "/v2/actor-runs/run1"):
            self.assertEqual(poll.query, {"waitForFinish": "60"})
        pages = fake.calls("GET", "/v2/datasets/ds1/items")
        self.assertEqual([p.query["offset"] for p in pages], ["0", "2", "4"])
        self.assertEqual(pages[0].query["clean"], "true")
        self.assertEqual(pages[0].query["format"], "json")

    def test_rows_of_a_failed_run_are_still_returned(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object()}, {}))
            fake.add("GET", "/v2/actor-runs/run1", (200, {"data": run_object(status="TIMED-OUT")}, {}))
            fake.add("GET", "/v2/datasets/ds1/items", dataset_pages(ROWS[:2]))
            result = make_client(fake).run({"category": "dentist", "location": "Austin, TX"})
        self.assertFalse(result.succeeded)
        self.assertEqual(result.status, "TIMED-OUT")
        self.assertEqual(len(result.items), 2)

    def test_zero_rows_is_a_normal_success(self):
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object(status="SUCCEEDED")}, {}))
            fake.add("GET", "/v2/datasets/ds1/items", dataset_pages([]))
            result = make_client(fake).run({"category": "dentist", "location": "Laramie, WY"})
        self.assertTrue(result.succeeded)
        self.assertEqual(result.items, [])
        self.assertEqual(fake.calls("GET", "/v2/actor-runs/run1"), [])  # already terminal: no polling

    def test_gives_up_waiting_but_says_the_run_continues(self):
        clock = FakeClock()
        with FakeApify() as fake:
            fake.add("POST", f"{ACTOR_PATH}/runs", (201, {"data": run_object()}, {}))
            fake.add("GET", "/v2/actor-runs/run1", (200, {"data": run_object(status="RUNNING")}, {}))
            client = make_client(fake, clock=clock)
            with self.assertRaises(RunNotFinished) as caught:
                client.run({"category": "dentist", "location": "Austin, TX"}, max_wait_secs=5)
        self.assertEqual(caught.exception.run["id"], "run1")
        self.assertIn("keeps running", str(caught.exception))
        self.assertTrue(clock.sleeps)  # it backed off between quick replies instead of spinning

    def test_reads_are_retried_on_server_errors(self):
        clock = FakeClock()
        with FakeApify() as fake:
            fake.add("GET", "/v2/actor-runs/run1",
                     (503, {"error": {"message": "busy"}}, {}),
                     (200, {"data": run_object(status="SUCCEEDED")}, {}))
            run = make_client(fake, clock=clock).get_run("run1")
        self.assertEqual(run["status"], "SUCCEEDED")
        self.assertEqual(len(fake.calls("GET", "/v2/actor-runs/run1")), 2)
        self.assertEqual(clock.sleeps, [2.0])

    def test_fetch_run_reads_an_existing_run_without_starting_one(self):
        with FakeApify() as fake:
            fake.add("GET", "/v2/actor-runs/abc", (200, {"data": run_object("abc", "SUCCEEDED", "dsX")}, {}))
            fake.add("GET", "/v2/datasets/dsX/items", dataset_pages(ROWS))
            result = make_client(fake).fetch_run("abc", view="email_ready")
        self.assertEqual(len(result.items), 5)
        self.assertEqual(fake.calls("POST", f"{ACTOR_PATH}/runs"), [])
        self.assertEqual(fake.calls("GET", "/v2/datasets/dsX/items")[0].query["view"], "email_ready")

    def test_a_full_page_reads_on_even_when_the_total_header_lags(self):
        # The total header is the dataset's item count, which can lag right after the Actor pushes
        # all its rows at once; stopping at it would silently drop rows the run was billed for.
        def lagging(request):
            offset, limit = int(request.query["offset"]), int(request.query["limit"])
            return 200, ROWS[offset:offset + limit], {"X-Apify-Pagination-Total": "2"}

        with FakeApify() as fake:
            fake.add("GET", "/v2/datasets/ds1/items", lagging)
            items = make_client(fake, page_size=2).get_items("ds1")
        self.assertEqual(items, ROWS)
        self.assertEqual([p.query["offset"] for p in fake.calls("GET", "/v2/datasets/ds1/items")], ["0", "2", "4"])

    def test_an_exact_multiple_of_the_page_size_ends_on_an_empty_page(self):
        with FakeApify() as fake:
            fake.add("GET", "/v2/datasets/ds1/items", dataset_pages(ROWS[:4]))
            items = make_client(fake, page_size=2).get_items("ds1")
        self.assertEqual(items, ROWS[:4])
        self.assertEqual([p.query["offset"] for p in fake.calls("GET", "/v2/datasets/ds1/items")], ["0", "2", "4"])

    def test_a_short_page_reads_on_while_the_total_header_says_more(self):
        with FakeApify() as fake:
            fake.add("GET", "/v2/datasets/ds1/items",
                     (200, ROWS[:1], {"X-Apify-Pagination-Total": "3"}),
                     (200, ROWS[1:3], {"X-Apify-Pagination-Total": "3"}))
            items = make_client(fake, page_size=5).get_items("ds1")
        self.assertEqual(items, ROWS[:3])
        self.assertEqual([p.query["offset"] for p in fake.calls("GET", "/v2/datasets/ds1/items")], ["0", "1"])

    def test_unknown_view_is_rejected_before_any_request(self):
        with FakeApify() as fake:
            with self.assertRaises(ValueError):
                make_client(fake).get_items("ds1", view="no_such_view")
        self.assertEqual(fake.requests, [])

    def test_unreachable_api_is_reported_after_retries(self):
        clock = FakeClock()
        client = LeadsClient(TOKEN, api_base_url="http://127.0.0.1:9", sleep=clock.sleep, clock=clock,
                             http_timeout=2, max_retries=2)
        with self.assertRaises(ApifyError) as caught:
            client.get_run("run1")
        self.assertIn("network error", str(caught.exception))
        self.assertEqual(clock.sleeps, [2.0, 4.0])


class TokenAndIdTest(unittest.TestCase):
    def test_token_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "  from-env  "}):
            client = LeadsClient()
        self.assertEqual(client._token, "from-env")

    def test_missing_token_explains_where_to_get_one(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ApifyError) as caught:
                LeadsClient()
        self.assertIn("APIFY_TOKEN", str(caught.exception))

    def test_repr_never_shows_the_token(self):
        self.assertNotIn(TOKEN, repr(LeadsClient(TOKEN)))

    def test_actor_ids(self):
        self.assertEqual(ACTOR_ID, "flash_scraper~local-business-leads")
        self.assertEqual(normalize_actor_id("flash_scraper/local-business-leads"), ACTOR_ID)
        self.assertEqual(LeadsClient(TOKEN, actor_id="me/my-copy").actor_id, "me~my-copy")
        with self.assertRaises(ValueError):
            normalize_actor_id("  ")


class BuildInputTest(unittest.TestCase):
    def test_one_category_and_one_city(self):
        self.assertEqual(build_input("dentist", "Austin, TX", max_items=25, onlyWithEmail=True),
                         {"category": "dentist", "location": "Austin, TX", "maxItems": 25, "onlyWithEmail": True})

    def test_lists_become_the_plural_fields(self):
        self.assertEqual(build_input(["dentist", "orthodontist"], ["Austin, TX", "Dallas, TX"]),
                         {"categories": ["dentist", "orthodontist"], "locations": ["Austin, TX", "Dallas, TX"]})

    def test_a_one_item_list_stays_singular_and_blanks_are_dropped(self):
        self.assertEqual(build_input(["gym", " "], None), {"category": "gym"})


if __name__ == "__main__":
    unittest.main()
