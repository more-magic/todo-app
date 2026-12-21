"""Rehearse the launcher against an in-memory project, including interrupted requests."""

from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

import launch

BODY = "\r\n".join(f"### {heading}\r\n\r\nAn example\r\n" for heading in launch.HEADINGS)


class Project:
    """Keep observable GitHub state between invocations."""

    def __init__(self, settings):
        """Start with one eligible issue."""
        self.issue = dict(number=7, title="Example", body=BODY, state="open",
                          user={"login": settings["maintainer"]}, labels=[{"name": settings["label"]}])
        self.column = "Ready for contract"
        self.files = {}
        self.pulls = {}

    def repo(self, path):
        """Return the requested issue."""
        assert path == "issues/7"
        return self.issue

    def read_card(self, number):
        """Read the current column."""
        return self.column, {}, "item"

    def move_card(self, number, expected, target):
        """Apply one expected transition."""
        assert self.column == expected
        self.column = target

    def find_pull(self, branch):
        """Look up the unique PR on a branch."""
        return self.pulls.get(branch)

    def start_branch(self, branch):
        """Preserve earlier commits when resuming."""
        self.files.setdefault(branch, self.files.get("main", {}).copy())

    def read_file(self, branch, path):
        """Read the saved file if present."""
        return self.files.get(branch, {}).get(path)

    def create_file(self, branch, path, content, message):
        """Refuse overwrites like the create-only GitHub request."""
        assert path not in self.files[branch]
        self.files[branch][path] = content

    def open_draft(self, number, branch, role):
        """Record one PR for this stage."""
        assert branch not in self.pulls
        self.pulls[branch] = dict(number=len(self.pulls) + 10, merged_at=None)
        return self.pulls[branch]


class LauncherTests(unittest.TestCase):
    def setUp(self):
        """Load the project settings and prepare a manual event."""
        self.config = tomllib.loads((Path(__file__).resolve().parents[2] / "pipeline.toml").read_text())
        self.settings = self.config["launcher"]
        self.project = Project(self.settings)
        self.event = {"inputs": {"issue": "7"}, "sender": {"login": self.settings["maintainer"]}}

    def dispatch(self):
        """Run one manual wake-up."""
        return launch.launch(self.project, "workflow_dispatch", self.event, self.config)

    def test_replay_after_failure_to_open_draft(self):
        """Reopen the publication step without executing the harness twice."""
        with patch.object(self.project, "open_draft", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.dispatch()
        self.project.issue["body"] = "Edited after pickup"
        with patch.object(launch, "simulate") as simulate:
            self.dispatch()
            self.dispatch()
            simulate.assert_not_called()
        self.assertEqual(len(self.project.pulls), 1)
        self.assertEqual(self.project.column, "Contract")

    def test_issue_guards(self):
        """Reject a closed issue, a PR, a missing label and an unrelated author."""
        for changes in (dict(state="closed"), dict(pull_request={}), dict(labels=[]), dict(user={"login": "other"})):
            with patch.dict(self.project.issue, changes):
                self.dispatch()
        self.event["sender"]["login"] = "other"
        self.dispatch()
        self.assertEqual(self.project.files, {})

    def test_ready_events(self):
        """Only the intended label or a ready issue status wakes the launcher."""
        event = dict(self.event, issue=self.project.issue, action="labeled", label={"name": "other"})
        self.assertIsNone(launch.issue_number("issues", event, self.settings))
        event["label"]["name"] = self.settings["label"]
        self.assertEqual(launch.issue_number("issues", event, self.settings), 7)
        event.update(action="status_changed", status={"name": "Ready for coding"})
        self.assertEqual(launch.issue_number("issues", event, self.settings), 7)
        self.project.column = "Ready for contract"
        launch.launch(self.project, "issues", event, self.config)
        self.assertFalse(self.project.files)

    def test_malformed_form(self):
        """Refuse empty and repeated answers before claiming a card."""
        for body in ("", BODY.replace("An example", "_No response_"), BODY + BODY):
            self.project.issue["body"] = body
            with self.assertRaises(ValueError):
                self.dispatch()
        self.assertEqual(self.project.column, "Ready for contract")

    def test_coding_rehearsal(self):
        """Exercise the short path with the actual simulation process."""
        self.project.column = "Ready for coding"
        self.dispatch()
        self.assertEqual(self.project.column, "Coding")
        self.assertIn(launch.PLAN.branch(7), self.project.pulls)

    def test_retry_uses_the_snapshot_and_stops_at_the_cap(self):
        """Do not sleep, refreeze an edit, or exceed the retry allowance."""
        self.settings.update(retries=1, retry_delay_seconds=60)
        with patch("launch.simulate", return_value=("timeout", None)) as run, patch("launch.time.time") as clock:
            clock.return_value = 10
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.dispatch()
            self.project.issue["body"] = "Edited"
            self.dispatch()
            self.assertEqual(run.call_count, 1)
            clock.return_value = 70
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.dispatch()
            self.assertIn(BODY, run.call_args.args[1])
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                self.dispatch()
            self.assertEqual(run.call_count, 2)

    def test_contract_merge(self):
        """Only a verified merge advances once and reuses the original intent."""
        self.dispatch()
        branch = launch.CONTRACT.branch(7)
        pull = dict(merged=False, base={"ref": "main", "repo": {"id": 1}},
                    head={"ref": branch, "repo": {"id": 1}}, user={"login": self.settings["writer"]})
        event = dict(number=10, pull_request=pull)
        launch.launch(self.project, "pull_request", event, self.config)
        self.assertEqual(self.project.column, "Contract")
        pull["merged"] = True
        with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
            launch.launch(self.project, "pull_request", event, self.config)
        self.project.pulls[branch]["merged_at"] = "today"
        self.project.files["main"] = self.project.files[branch]
        self.project.issue["body"] = "Edited"
        for _ in range(2):
            launch.launch(self.project, "pull_request", event, self.config)
        self.assertEqual(self.project.column, "Coding")
        self.assertEqual(len(self.project.pulls), 2)
        self.assertIn(BODY, self.project.files[launch.PLAN.branch(7)]["changes/7/intent.md"])
