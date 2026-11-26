import threading
import unittest
from unittest import mock

from tests.helpers import KEY, SHA, ServiceCase, passed_review, pr_review, wait_for
from vader import config
from vader.engine import Review
from vader.github import parse_pr_ref


class ServiceTests(ServiceCase):
    def test_requests_without_the_key_are_refused(self):
        self.assertEqual(self.client.get("/status").status_code, 401)
        self.assertEqual(self.client.get("/status", headers={"X-Vader-Key": "wrong"}).status_code, 401)

    def test_status(self):
        s = self.client.get("/status", headers=KEY).json()
        self.assertTrue(s["enabled"])
        self.assertEqual(s["model"], "fake:1b")

    def test_stop_then_submit_is_refused(self):
        self.client.post("/control", json={"action": "stop"}, headers=KEY)
        r = self.client.post("/reviews", json={"text": "+x"}, headers=KEY)
        self.assertEqual(r.status_code, 409)

    def test_submit_runs_and_events_report_it(self):
        r = self.client.post("/reviews", json={"text": "TITLE: t\nDIFF:\n+x", "validators": ["logic"]}, headers=KEY)
        self.assertEqual(r.status_code, 200)
        review_id = r.json()["id"]
        status = lambda: self.client.get(f"/reviews/{review_id}", headers=KEY).json()["status"]  # noqa: E731
        self.assertTrue(wait_for(lambda: status() == "done"))
        review = self.client.get(f"/reviews/{review_id}", headers=KEY).json()
        self.assertEqual(review["validators"], ["correctness"])
        self.assertEqual(review["verdict"], "PASS")
        kinds = [e["type"] for e in self.client.get("/events", headers=KEY).json()["events"]]
        self.assertIn("review_done", kinds)

    def test_unknown_validator_and_empty_diff_are_rejected(self):
        self.assertEqual(self.client.post("/reviews", json={"text": "+x", "validators": ["nope"]},
                                          headers=KEY).status_code, 400)
        self.assertEqual(self.client.post("/reviews", json={"text": "TITLE: only a title"},
                                          headers=KEY).status_code, 400)

    def test_pr_review_fetches_through_vader(self):
        fake_poller = mock.Mock()
        fake_poller.review_for_pr.return_value = Review(
            source="github", validators=[], title="Add order search", diff="+x",
            meta={"repo": "o/r", "number": 8, "url": "https://github.com/o/r/pull/8", "author": "me",
                  "pr_key": "o/r#8", "sha": "abc"})
        r = self.app_with(fake_poller).post("/reviews/pr", json={"ref": "#8", "validators": ["qa"]}, headers=KEY)
        self.assertEqual(r.status_code, 200, r.text)
        fake_poller.review_for_pr.assert_called_once_with("o/r", 8)
        review = self.engine.get(r.json()["id"])
        self.assertEqual(review.validators, ["qa"])
        self.assertEqual(r.json()["title"], "Add order search")

    def test_pr_review_needs_github(self):
        with mock.patch.object(config, "GITHUB_TOKEN", ""):
            r = self.client.post("/reviews/pr", json={"ref": "8"}, headers=KEY)
        self.assertEqual(r.status_code, 400)

    def test_model_switch_rules(self):
        with mock.patch("vader.service.models.check_selectable", return_value="`x:1b` isn't in the allowed list"):
            r = self.client.post("/model", json={"name": "x:1b"}, headers=KEY)
        self.assertEqual(r.status_code, 400)
        with mock.patch("vader.service.models.check_selectable", return_value=None), \
             mock.patch("vader.service.models.ensure_only"):
            r = self.client.post("/model", json={"name": "gpt-oss:20b"}, headers=KEY)
            self.assertEqual(r.json()["model"], "gpt-oss:20b")
            self.assertEqual(self.state.model, "gpt-oss:20b")
            self.engine._running = Review(source="slack", validators=["qa"])  # a review in progress
            r = self.client.post("/model", json={"name": "fake:1b"}, headers=KEY)
            self.engine._running = None
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.state.model, "gpt-oss:20b")

    def test_a_review_queued_while_a_switch_is_loading_waits_for_the_load(self):
        lock, active, order = threading.Lock(), [0], []
        overlaps, loading, release = [], threading.Event(), threading.Event()

        def load(name, gate=None):
            with lock:
                active[0] += 1
                overlaps.append(active[0])
                order.append(name)
            if gate:
                loading.set()
                gate.wait(5)
            with lock:
                active[0] -= 1

        self.engine._prepare = load  # the review's own load
        with mock.patch("vader.service.models.check_selectable", return_value=None), \
             mock.patch("vader.service.models.ensure_only", side_effect=lambda name: load(name, release)):
            self.client.post("/model", json={"name": "gpt-oss:20b"}, headers=KEY)
            self.assertTrue(loading.wait(5))
            r = self.client.post("/reviews", json={"text": "+x", "validators": ["qa"]}, headers=KEY)
            review_id = r.json()["id"]
            self.assertTrue(wait_for(lambda: self.engine.busy))  # the worker has picked it up...
            self.assertFalse(wait_for(lambda: len(order) > 1, timeout=0.1))  # ...but doesn't load until the switch has
            release.set()
            self.assertTrue(wait_for(lambda: self.engine.get(review_id).status == "done"))
        self.assertEqual((order, max(overlaps)), (["gpt-oss:20b", "gpt-oss:20b"], 1))
        self.assertIn("model_ready", [e["type"] for e in self.events.since(0)])

    def test_the_slack_bots_other_endpoints(self):
        r = self.client.post("/automation", json={"enabled": True}, headers=KEY).json()
        self.assertEqual((r, self.state.automation), ({"automation": True, "github_configured": False}, True))
        self.assertEqual(self.client.post("/control", json={"action": "pause"}, headers=KEY).status_code, 400)
        with mock.patch("vader.service.models.catalog", return_value=("fake:1b", [])), \
             mock.patch("vader.service.models.assignments", return_value={"qa": "other:1b"}):
            m = self.client.get("/models", headers=KEY).json()
        self.assertEqual((m["active"], m["validators"]["qa"], m["validators"]["security"]),
                         ("fake:1b", "other:1b", "fake:1b"))
        # Where an automatic review's results go, once the bot has posted its Slack thread.
        review = Review(source="github", validators=["qa"])
        self.engine._reviews[review.id] = review
        thread = {"channel": "C1", "thread_ts": "1.2"}
        self.client.post(f"/reviews/{review.id}/reply-to", json={"reply_to": thread}, headers=KEY)
        self.assertEqual(review.reply_to, thread)
        self.assertEqual(self.client.post("/reviews/nope/reply-to", json={"reply_to": thread},
                                          headers=KEY).status_code, 404)


class CommandEndpointTests(ServiceCase):
    """Dry runs, cancelling, the latest results, merging by a person, and questions."""

    def test_dry_flag_reaches_the_review(self):
        fake = mock.Mock()
        fake.review_for_pr.return_value = pr_review(validators=[])
        r = self.app_with(fake).post("/reviews/pr", json={"ref": "42", "dry": True}, headers=KEY)
        self.assertTrue(self.engine.get(r.json()["id"]).dry)

    def test_cancel_by_review_id_or_pr(self):
        self.state.set(enabled=False)  # keep them queued
        for review in (pr_review(), Review(source="slack", validators=["qa"], diff="+y")):
            self.engine._queue.append(review)
            self.engine._reviews[review.id] = review
        pasted = list(self.engine._reviews.values())[1]
        with mock.patch.object(config, "GITHUB_REPOS", ["o/r"]):
            by_pr = self.client.post("/reviews/cancel", json={"target": "#42", "by": "<@U1>"}, headers=KEY)
            missing = self.client.post("/reviews/cancel", json={"target": "43", "by": "<@U1>"}, headers=KEY)
        by_id = self.client.post("/reviews/cancel", json={"target": pasted.id, "by": "<@U1>"}, headers=KEY)
        self.assertEqual(by_pr.json()["cancelled"][0]["pr"]["number"], 42)
        self.assertEqual(by_id.json()["cancelled"][0]["id"], pasted.id)
        self.assertEqual(missing.status_code, 404)

    def test_recent_results(self):
        self.state.add_recent(passed_review().record())
        self.state.add_recent(dict(passed_review().record(), pr_key="o/r#43", id="other"))
        with mock.patch.object(config, "GITHUB_REPOS", ["o/r"]):
            one = self.client.get("/recent", params={"ref": "42"}, headers=KEY).json()["reviews"]
        every = self.client.get("/recent", headers=KEY).json()["reviews"]
        self.assertEqual(([r["pr_key"] for r in one], [r["id"] for r in every][0]), (["o/r#42"], "other"))

    def test_merge_goes_to_the_poller_and_not_while_stopped(self):
        fake = mock.Mock()
        fake.merge_by_person.return_value = {"status": "merged", "message": "Merged"}
        client = self.app_with(fake)
        r = client.post("/merge", json={"ref": "42", "by": "Ada", "confirm": SHA}, headers=KEY)
        self.assertEqual(r.json()["status"], "merged")
        fake.merge_by_person.assert_called_once_with("o/r", 42, "Ada", SHA)
        self.state.set(enabled=False)
        self.assertEqual(client.post("/merge", json={"ref": "42", "by": "Ada"}, headers=KEY).status_code, 409)

    def test_questions_are_queued_and_empty_ones_refused(self):
        fake = mock.Mock()
        fake.review_for_pr.return_value = pr_review(validators=["qa"])
        client = self.app_with(fake)
        self.assertEqual(client.post("/questions/pr", json={"ref": "42", "question": "  "},
                                     headers=KEY).status_code, 400)
        r = client.post("/questions/pr", json={"ref": "42", "question": "Is the cache ever cleared?"}, headers=KEY)
        review = self.engine.get(r.json()["id"])
        self.assertEqual((review.question, review.validators), ("Is the cache ever cleared?", []))


class PrRefTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_pr_ref("42", "o/r"), ("o/r", 42))
        self.assertEqual(parse_pr_ref("#42", "o/r"), ("o/r", 42))
        self.assertEqual(parse_pr_ref("x/y#4", "o/r"), ("x/y", 4))
        self.assertEqual(parse_pr_ref("<https://github.com/owner/repo/pull/9>", None),
                         ("owner/repo", 9))

    def test_bad_refs(self):
        with self.assertRaises(ValueError):
            parse_pr_ref("forty-two", "o/r")
        with self.assertRaises(ValueError):
            parse_pr_ref("42", None)


if __name__ == "__main__":
    unittest.main()
