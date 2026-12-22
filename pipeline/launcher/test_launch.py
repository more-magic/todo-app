"""Exercise the launcher against an in-memory project, including interrupted requests."""

from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

import launch

BODY = "\r\n".join(f"### {heading}\r\n\r\nAn example\r\n" for heading in launch.HEADINGS)
NORMAL_BODY = BODY.replace("\r\n", "\n")


class Project:
    """Keep observable GitHub state between invocations."""

    def __init__(self, settings):
        """Start with one eligible issue."""
        self.issue = dict(number=7, title="Example", body=BODY, state="open",
                          user={"login": settings["maintainer"]}, labels=[])
        self.column = "Ready for contract"
        self.files = {}
        self.pulls = {}
        self.contract_pull = None

    def repo(self, path):
        """Read the current issue or pull request by number."""
        if path == "pulls/10":
            return self.contract_pull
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


class LauncherTests(unittest.TestCase):
    def setUp(self):
        """Load the project settings and prepare a manual event."""
        self.config = tomllib.loads((Path(__file__).resolve().parents[2] / "pipeline.toml").read_text())
        self.settings = self.config["launcher"]
        self.project = Project(self.settings)
        self.actor = self.settings["maintainer"]

    def test_only_verified_merge_advances_once(self):
        """Ignore lookalike PRs and never start the disabled planner."""
        self.project.column = "Contract"
        self.project.files["main"] = {"changes/7/intent.md": NORMAL_BODY}
        self.project.contract_pull = dict(merged=True, base=dict(ref="main", repo=dict(id=1)),
                                          user=dict(login=self.settings["writer"]),
                                          head=dict(ref="agent/contract-7", repo=dict(id=2)))
        self.project.pulls["agent/contract-7"] = dict(number=10, merged_at="today")
        self.assertEqual(launch.advance_merged_contract(self.project, self.config, 10), "Unrelated pull request")
        self.project.contract_pull["head"]["repo"]["id"] = 1
        self.assertEqual(launch.advance_merged_contract(self.project, self.config, 10), "Ready for coding")
        self.assertIn("already", launch.advance_merged_contract(self.project, self.config, 10))

    def test_invalid_scenario_arguments(self):
        """Reject missing or invalid targets before contacting GitHub."""
        with patch("sys.stderr"):
            for args in (["run", "--role", "contract_author", "--issue", "0"], ["resume", "--pr", "1"],
                         ["contract-merged", "--issue", "1"], ["start"]):
                with self.assertRaises(SystemExit):
                    launch.parse_arguments(args)

    def test_malformed_form(self):
        """Refuse empty and repeated answers before claiming a card."""
        for body in ("", BODY.replace("An example", "_No response_"), BODY + BODY):
            self.project.column = "Ready for contract"
            self.project.issue["body"] = body
            with self.assertRaises(ValueError):
                launch.format_validated_intent(self.project.issue)
            self.assertEqual(self.project.column, "Ready for contract")
        self.assertFalse(self.project.files)

    def test_nested_heading_and_crlf(self):
        """Keep Markdown in answers and normalize the entire intent to LF."""
        body = BODY.replace("An example", "### Background\r\nAn example", 1)
        intent = launch.format_validated_intent(dict(title="Title", body=body))
        self.assertEqual(intent, "# Title\n\n" + body.replace("\r\n", "\n") + "\n")

    def test_optional_bug_field_cannot_fill_in_for_examples(self):
        """Reject empty examples even when the optional bug field has content."""
        body = BODY.rsplit("An example", 1)[0] + "### Caused by\n#9"
        with self.assertRaisesRegex(ValueError, "Confirmed examples"):
            launch.format_validated_intent(dict(title="Title", body=body))
