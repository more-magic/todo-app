"""Rehearse the launcher against an in-memory project, including interrupted requests."""

from pathlib import Path
import re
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
                          user={"login": settings["maintainer"]}, labels=[{"name": settings["label"]}])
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
        self.actor = self.settings["maintainer"]

    def run_launcher(self, *arguments):
        """Pass the same command arguments as the workflow to the in-memory project."""
        args = launch.parse_arguments(arguments)
        return launch.run_scenario(self.project, self.config, args, self.actor)

    def dispatch(self):
        """Run the manual recovery job."""
        return self.run_launcher("resume", "--issue", "7")

    def test_workflow_commands(self):
        """Each job passes a fixed scenario and a number to the same entry point."""
        workflow = (launch.HERE.parents[1] / ".github/workflows/launcher.yml").read_text()
        for scenario, flag in (("start", "--issue"), ("contract-merged", "--pr"), ("resume", "--issue")):
            self.assertIn(f"  {scenario}:", workflow)
            self.assertIn(f"launch.py {scenario} {flag}", workflow)

    def test_workflow_filter_matches_launcher(self):
        """Keep the pre-run label, status and branch filters aligned with the Python settings."""
        workflow = (launch.HERE.parents[1] / ".github/workflows/launcher.yml").read_text()
        label = self.settings["label"]
        self.assertIn(f"github.event.label.name == '{label}'", workflow)
        self.assertIn(f"contains(github.event.issue.labels.*.name, '{label}')", workflow)
        statuses = re.findall(r"github.event.status.name == '([^']+)'", workflow)
        self.assertCountEqual(statuses, [launch.CONTRACT.ready, launch.PLAN.ready])
        prefix, suffix = launch.CONTRACT.branch_name(123).split("123")
        self.assertIn(f"startsWith(github.head_ref, '{prefix}')", workflow)
        self.assertIn(f"endsWith(github.head_ref, '{suffix}')", workflow)

    def test_replay_after_failure_to_open_draft(self):
        """Reopen the publication step without executing the harness twice."""
        with patch.object(self.project, "open_draft", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.dispatch()
        self.project.issue["body"] = "Edited after pickup"
        with patch.object(launch, "run_simulator") as simulate:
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
        self.actor = "other"
        self.dispatch()
        self.assertEqual(self.project.files, {})

    def test_start_rechecks_the_current_column(self):
        """Ignore an out-of-date status change before spending an attempt."""
        self.run_launcher("start", "--issue", "7", "--expected-column", "Ready for coding")
        self.assertFalse(self.project.files)
        self.run_launcher("start", "--issue", "7", "--expected-column", "Ready for contract")
        self.assertIn(launch.CONTRACT.branch_name(7), self.project.pulls)

    def test_start_cannot_resume_an_active_card(self):
        """Only manual recovery may continue a claimed card."""
        self.project.column = "Contract"
        self.run_launcher("start", "--issue", "7", "--expected-column", "")
        self.assertFalse(self.project.files)
        self.dispatch()
        self.assertEqual(len(self.project.pulls), 1)

    def test_start_with_label_only(self):
        """A label trigger has no expected column and still requires the maintainer."""
        self.actor = "other"
        self.run_launcher("start", "--issue", "7", "--expected-column", "")
        self.assertFalse(self.project.files)
        self.actor = self.settings["maintainer"]
        self.run_launcher("start", "--issue", "7", "--expected-column", "")
        self.assertEqual(self.project.column, "Contract")

    def test_invalid_scenario_arguments(self):
        """Reject missing or invalid targets before contacting GitHub."""
        with patch("sys.stderr"):
            for args in (["start", "--issue", "0"], ["resume", "--pr", "1"],
                         ["contract-merged", "--issue", "1"], ["start"]):
                with self.assertRaises(SystemExit):
                    launch.parse_arguments(args)

    def test_malformed_form(self):
        """Refuse empty and repeated answers before claiming a card."""
        for body in ("", BODY.replace("An example", "_No response_"), BODY + BODY):
            self.project.column = "Ready for contract"
            self.project.issue["body"] = body
            with self.assertRaises(ValueError):
                self.dispatch()
            self.assertEqual(self.project.column, "Backlog")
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

    def test_invalid_result_counts_as_failure(self):
        """Apply the retry cap to a successful exit without usable output."""
        self.settings["retries"] = 0
        with patch("launch.run_command_with_timeout", return_value="success") as run:
            with self.assertRaisesRegex(RuntimeError, "error"):
                self.dispatch()
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                self.dispatch()
            run.assert_called_once()
        self.assertFalse(self.project.pulls)

    def test_empty_and_undecodable_results(self):
        """Reject blank and non-UTF-8 files from otherwise successful commands."""
        for content in (b"", b"  \n", b"\xff"):
            def write_result(command, workspace, timeout):
                """Write a malformed result in the simulation directory."""
                (workspace / "result.md").write_bytes(content)
                return "success"
            with patch("launch.run_command_with_timeout", side_effect=write_result):
                self.assertEqual(launch.run_simulator(launch.PLAN, "text", 1), ("error", None))

    def test_coding_rehearsal(self):
        """Exercise the short path with the actual simulation process."""
        self.project.column = "Ready for coding"
        self.dispatch()
        self.assertEqual(self.project.column, "Coding")
        self.assertIn(launch.PLAN.branch_name(7), self.project.pulls)

    def test_retry_uses_the_snapshot_and_stops_at_the_cap(self):
        """Do not sleep, refreeze an edit, or exceed the retry allowance."""
        self.settings.update(retries=1, retry_delay_seconds=60)
        with patch("launch.run_simulator", return_value=("timeout", None)) as run, patch("launch.time.time") as clock:
            clock.return_value = 10
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.dispatch()
            self.project.issue["body"] = "Edited"
            self.dispatch()
            self.assertEqual(run.call_count, 1)
            clock.return_value = 70
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.dispatch()
            self.assertIn(NORMAL_BODY, run.call_args.args[1])
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                self.dispatch()
            self.assertEqual(run.call_count, 2)

    def merged_contract(self):
        """Return the live PR details after our contract draft merged."""
        pull = dict(merged=True, base={"ref": "main", "repo": {"id": 1}},
                    head={"ref": launch.CONTRACT.branch_name(7), "repo": {"id": 1}},
                    user={"login": self.settings["writer"]})
        return pull

    def test_unrelated_merges_do_not_read_the_board(self):
        """Reject forks, deleted head repositories and unrelated PR authors."""
        for changes in (dict(user=dict(login="other")), dict(head=dict(repo={"id": 2})), dict(head=dict(repo=None))):
            self.project.contract_pull = self.merged_contract()
            self.project.contract_pull.update(changes)
            with patch.object(self.project, "read_card") as read_card:
                self.run_launcher("contract-merged", "--pr", "10")
                read_card.assert_not_called()

    def test_planner_receives_its_own_retry_budget(self):
        """A failure inherited from a merged contract cannot spend a planner retry."""
        self.settings.update(retries=1, retry_delay_seconds=0)
        with patch("launch.run_simulator", return_value=("timeout", None)):
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.dispatch()
        self.dispatch()
        branch = launch.CONTRACT.branch_name(7)
        self.project.pulls[branch]["merged_at"] = "today"
        self.project.files["main"] = self.project.files[branch]
        with patch("launch.run_simulator", return_value=("timeout", None)):
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                self.project.contract_pull = self.merged_contract()
                self.run_launcher("contract-merged", "--pr", "10")
        self.dispatch()
        self.assertIn(launch.PLAN.branch_name(7), self.project.pulls)

    def test_contract_merge(self):
        """Only a verified merge advances once and reuses the original intent."""
        self.dispatch()
        branch = launch.CONTRACT.branch_name(7)
        pull = self.project.contract_pull = self.merged_contract()
        pull["merged"] = False
        self.run_launcher("contract-merged", "--pr", "10")
        self.assertEqual(self.project.column, "Contract")
        pull["merged"] = True
        with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
            self.run_launcher("contract-merged", "--pr", "10")
        self.project.pulls[branch]["merged_at"] = "today"
        self.project.files["main"] = self.project.files[branch]
        self.project.issue["body"] = "Edited"
        for _ in range(2):
            self.run_launcher("contract-merged", "--pr", "10")
        self.assertEqual(self.project.column, "Coding")
        self.assertEqual(len(self.project.pulls), 2)
        self.assertIn(NORMAL_BODY, self.project.files[launch.PLAN.branch_name(7)]["changes/7/intent.md"])
