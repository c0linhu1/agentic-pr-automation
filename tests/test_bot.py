"""The Slack bot's commands: what each /vader command asks Vader for, and what it says back."""
import importlib
import inspect
import os
import re
import sys
import unittest
from unittest import mock

from slack_bot import fmt
from slack_bot.vader_client import VaderError, VaderUnavailable
from tests.helpers import SHA


def load_bot():
    """Import bot.py with fake tokens, without .env.slack or a connection to Slack."""
    env = {"SLACK_BOT_TOKEN": "xoxb-test", "SLACK_APP_TOKEN": "xapp-test", "VADER_API_KEY": "k",
           "SLACK_NOTIFY_CHANNEL": ""}
    with mock.patch.dict(os.environ, env), mock.patch("dotenv.load_dotenv"), mock.patch("slack_bolt.App"):
        sys.modules.pop("slack_bot.bot", None)
        return importlib.import_module("slack_bot.bot")


bot = load_bot()


PR = {"repo": "o/r", "number": 42, "url": "https://github.com/o/r/pull/42"}


class BotCase(unittest.TestCase):
    """The bot with a fake Vader; U1 may merge. command() runs one /vader command and keeps the replies."""

    def setUp(self):
        self.vader = self.enterContext(mock.patch.object(bot, "vader"))
        self.vader.submit_pr.return_value = {"id": "r1", "position": 1, "title": "Add search",
                                             "meta": dict(PR, author="dev")}
        self.vader.submit.return_value = {"id": "r2", "position": 1}
        self.enterContext(mock.patch.object(bot, "person", side_effect=lambda user: "Ada"))
        self.enterContext(mock.patch.object(bot, "MERGERS", {"U1"}))
        self.enterContext(mock.patch.dict(bot.pending_merges, clear=True))
        self.private, self.public = [], []

    def command(self, text, user="U1"):
        bot.handle_command(text, user, "C1", None, private=self.private.append, public=self.public.append)


class CommandTests(BotCase):

    def test_pr_reviews(self):
        self.command("pr 42")
        self.assertEqual(self.vader.submit_pr.call_args.args[:2], ("42", None))  # all six validators
        self.command("pr 42 security")
        self.assertEqual(self.vader.submit_pr.call_args.args[:2], ("42", ["security"]))
        self.command("pr")
        self.assertIn("Usage: `/vader pr", self.private[-1])

    def test_pasted_reviews(self):
        self.command("run qa +x &amp;&amp; y")  # Slack's escaping is undone before Vader sees the code
        self.assertEqual(self.vader.submit.call_args.args[:2], ("+x && y", ["qa"]))
        self.command("review TITLE: t\nDIFF:\n+x")
        self.assertEqual(self.vader.submit.call_args.args[:2], ("TITLE: t\nDIFF:\n+x", None))
        self.vader.submit.reset_mock()
        self.command("review")
        self.command("run")
        self.vader.submit.assert_not_called()
        self.assertIn("Give me something to review", self.private[0])
        self.assertIn("Usage: `/vader run", self.private[1])

    def test_controls(self):
        self.vader.control.return_value = {"running": None}
        self.command("stop")
        self.vader.control.assert_called_with("stop")
        self.assertIn("stopped Vader", self.public[-1])
        self.vader.automation.return_value = {"automation": True, "github_configured": True}
        self.command("auto on")
        self.vader.automation.assert_called_with(True)
        self.command("auto maybe")
        self.assertIn("Usage: `/vader auto on`", self.private[-1])
        self.command("model gpt-oss:20b")
        self.vader.switch_model.assert_called_with("gpt-oss:20b")

    def test_help_unknown_commands_and_vader_being_down(self):
        self.command("")
        self.assertIn("*Vader* runs six validators", self.private[-1])
        self.command("bogus")
        self.assertIn("Unknown command `bogus`", self.private[-1])
        self.vader.status.side_effect = VaderUnavailable("refused")
        self.command("status")
        self.assertEqual(self.private[-1], bot.NOT_RUNNING)
        self.vader.switch_model.side_effect = VaderError("`x:1b` isn't in the allowed list")
        self.command("model x:1b")
        self.assertEqual(self.private[-1], ":x: `x:1b` isn't in the allowed list")

    def test_a_mention_is_read_as_a_command(self):
        self.assertEqual(bot.LEADING_MENTIONS.sub("", "<@U0VADER> <@U0OTHER> pr 42"), "pr 42")


class DryCancelLastMergeAskTests(BotCase):
    ABOUT = {"pr": PR, "title": "Add search", "base": "staging", "sha": SHA}

    def test_pr_takes_a_validator_and_dry_in_either_order(self):
        self.command("pr 42 dry")
        self.assertEqual(self.vader.submit_pr.call_args.args[::3], ("42", True))
        self.command("pr 42 dry qa")
        self.assertEqual(self.vader.submit_pr.call_args.args[1:4:2], (["qa"], True))
        self.command("pr 42 qa security")
        self.assertIn("Usage: `/vader pr", self.private[-1])

    def test_only_listed_users_can_merge(self):
        self.command("merge 42", user="U2")
        self.vader.merge.assert_not_called()
        self.assertIn("add your Slack ID (`U2`) to VADER_MERGERS", self.private[-1])

    def test_merge_asks_are_you_sure_then_merges_on_yes(self):
        self.vader.merge.return_value = dict(self.ABOUT, status="confirm", warnings=["Vader hasn't reviewed this "
                                             "commit."], findings=[])
        self.command("merge 42")
        self.assertEqual(self.vader.merge.call_args.args, ("42", "Ada", None))
        self.assertIn("Are you sure? To merge anyway, run `/vader merge 42 yes`", self.private[-1])
        self.vader.merge.return_value = dict(self.ABOUT, status="merged", message="Merged into `staging` (9876543).",
                                             warnings=["Vader hasn't reviewed this commit."])
        self.command("merge #42 yes")
        self.assertEqual(self.vader.merge.call_args.args, ("#42", "Ada", SHA))  # the commit the warnings were for
        self.assertIn("<@U1> merged <https://github.com/o/r/pull/42|o/r#42> _Add search_ into `staging`",
                      self.public[-1])

    def test_yes_without_seeing_the_warnings_first_doesnt_skip_them(self):
        self.vader.merge.return_value = dict(self.ABOUT, status="confirm", warnings=["CI failed: build."],
                                             findings=[])
        self.command("merge 42 yes")
        self.assertEqual(self.vader.merge.call_args.args[2], None)
        self.assertNotIn("changed since you looked", self.private[-1])

    def test_commands_lists_every_command_the_bot_handles(self):
        self.command("commands")
        self.assertTrue(self.private[-1].startswith("*Vader commands*"))
        source = inspect.getsource(bot.handle_command)
        handled = set(re.findall(r'sub == "(\w+)"', source))
        for group in re.findall(r"sub in \(([^)]*)\)", source):
            handled |= set(re.findall(r'"(\w+)"', group))
        listed = {c.split()[1] for c, _ in fmt.COMMANDS if c.startswith("/vader ")}
        self.assertEqual(handled - listed, set())

    def test_cancel_and_last(self):
        self.vader.cancel.return_value = {"cancelled": [{"id": "r1", "title": "Add search", "running": True,
                                                         "pr": PR}]}
        self.command("cancel 42")
        self.assertEqual(self.vader.cancel.call_args.args, ("42", "<@U1>"))
        self.assertIn("cancelled the review of <https://github.com/o/r/pull/42|o/r#42> _Add search_: it stops "
                      "before its next validator.", self.public[-1])
        self.vader.recent.return_value = {"reviews": []}
        self.command("last 42")
        self.assertEqual(self.private[-1], "No finished reviews of PR `42` are on record.")

    def test_ask_needs_a_pr_and_a_question(self):
        self.vader.ask_pr.return_value = {"id": "q1", "position": 1, "title": "Add search", "meta": PR}
        self.command("ask 42 is the cache ever cleared?")
        self.assertEqual(self.vader.ask_pr.call_args.args[:2], ("42", "is the cache ever cleared?"))
        self.command("ask 42")
        self.assertIn("Usage: `/vader ask", self.private[-1])


class EventTests(unittest.TestCase):
    def test_an_automatic_review_gets_its_own_thread(self):
        vader = self.enterContext(mock.patch.object(bot, "vader"))
        post = self.enterContext(mock.patch.object(bot, "post", return_value={"channel": "C1", "ts": "9.9"}))
        review = {"id": "r3", "source": "github", "reply_to": None, "title": "t",
                  "meta": {"url": "https://github.com/o/r/pull/4", "repo": "o/r", "number": 4, "author": "dev"}}
        bot.handle_event({"type": "review_queued", "review": review, "position": 1})
        thread = {"channel": "C1", "thread_ts": "9.9"}
        vader.set_reply_to.assert_called_once_with("r3", thread)  # so the results go to that thread
        bot.handle_event({"type": "review_started", "review": dict(review, validators=["qa"], models={}, model="m",
                                                                    files=[], parts=1, skipped_files=[])})
        self.assertEqual(post.call_args.args[0], thread)
        bot.threads.clear()


if __name__ == "__main__":
    unittest.main()
