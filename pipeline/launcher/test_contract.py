"""Exercise the manual contract path without a subscription or network."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import contract
import launch
from test_launch import BODY, Project

TESTS = "import unittest\nclass Check(unittest.TestCase):\n    def test_document(self): self.fail()"
FOLDER = "app/backend/contract"
RESULT = json.dumps(
    dict(subtype="success", is_error=False, result=json.dumps(dict(folder=FOLDER, criteria="A criterion", tests=TESTS)))
)
ENV = dict(
    DOCKER_TOKEN="test",
    DOCKER_USERNAME="test",
    CLAUDE_CODE_OAUTH_TOKEN="test",
    GITHUB_SERVER_URL="https://github.com",
    GITHUB_REPOSITORY="a/b",
    GITHUB_RUN_ID="42",
)


class ContractTests(unittest.TestCase):
    def setUp(self):
        """Create an issue with a frozen board approval."""
        self.settings = dict(maintainer="owner", label="demo")
        self.author = dict(live=True, model="sonnet", timeout_seconds=30, app_folder="app")
        self.config = dict(launcher=self.settings, roles=dict(contract_author=self.author, planner=dict(live=False)))
        self.project = Project(self.settings)
        self.project.column = "Contract"
        self.intent = launch.format_validated_intent(self.project.issue)
        self.project.files["agent/intent-7"] = {"changes/7/intent.md": self.intent}

    def request_live_contract(self, actor="owner"):
        """Request the manual author scenario."""
        args = launch.parse_arguments(["run", "--role", "contract_author", "--issue", "7"])
        return launch.run_scenario(self.project, self.config, args, actor)

    def test_reject_invalid_roles_before_accessing_github(self):
        """Refuse typos, unsafe names, disabled roles and roles without handlers."""
        self.config["roles"]["../contract_author"] = self.author
        self.config["roles"]["reviewer"] = self.author
        for role, reason in (
            ("typo", "Unknown"),
            ("../contract_author", "Unknown"),
            ("planner", "disabled"),
            ("reviewer", "No live handler"),
        ):
            args = launch.parse_arguments(["run", "--role", role, "--issue", "7"])
            with patch.object(self.project, "repo") as api, self.assertRaisesRegex(ValueError, reason):
                launch.run_scenario(self.project, self.config, args, "owner")
            api.assert_not_called()

    def test_validate_live_settings(self):
        """Reject ambiguous enablement, missing models and invalid timeouts."""
        for overrides in (
            dict(live="true"),
            dict(model=""),
            dict(model="simulation"),
            dict(timeout_seconds=0),
            dict(timeout_seconds=True),
        ):
            with patch.dict(self.author, overrides), self.assertRaises(ValueError):
                self.request_live_contract()

    def test_use_selected_role_settings(self):
        """Pass the selected model and timeout to the live handler."""
        with patch("launch.open_contract_pull_request") as publish:
            self.request_live_contract()
            publish.assert_called_once_with(self.project, 7, self.intent, self.author)

    def test_freeze_issue_before_claim_and_reuse_after_failure(self):
        """Freeze the approved text once and let the maintainer resume an interrupted run."""
        self.project.column = "Ready for contract"
        self.project.files.clear()
        self.project.read_approved_issue = Mock(return_value=self.project.issue)
        with patch("launch.open_contract_pull_request") as publish:
            publish.side_effect = [RuntimeError("interrupted"), "ok"]
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.request_live_contract()
            self.assertEqual(self.project.column, "Contract")
            self.assertEqual(self.project.files["agent/intent-7"]["changes/7/intent.md"], self.intent)
            self.assertEqual(self.request_live_contract(), "ok")
            self.project.read_approved_issue.assert_called_once_with(7, "Ready for contract")

    def test_hidden_content_writes_nothing_and_moves_no_card(self):
        """Refuse an approved issue before creating a branch, a file or a card move."""
        self.project.column = "Ready for contract"
        self.project.files.clear()
        self.project.issue["body"] = BODY + "<!-- hidden -->"
        self.project.read_approved_issue = Mock(return_value=self.project.issue)
        with patch("launch.open_contract_pull_request") as publish:
            with self.assertRaisesRegex(ValueError, "HTML comment"):
                self.request_live_contract()
            publish.assert_not_called()
        self.assertEqual(self.project.column, "Ready for contract")
        self.assertFalse(self.project.files)

    def test_only_matching_intent_reaches_author(self):
        """Reject unauthorized requests, stale cards and changed or missing snapshots."""
        with patch("launch.open_contract_pull_request") as publish:
            self.request_live_contract("other")
            self.project.column = "Coding"
            with self.assertRaisesRegex(RuntimeError, "Contract"):
                self.request_live_contract()
            self.project.column = "Contract"
            self.project.issue["body"] = BODY + "edited"
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.request_live_contract()
            self.project.files.clear()
            with self.assertRaisesRegex(RuntimeError, "Missing frozen"):
                self.request_live_contract()
            publish.assert_not_called()

    def test_missing_credentials(self):
        """Stop before starting a sandbox when credentials are missing."""
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(RuntimeError, "DOCKER_TOKEN"):
            self.request_live_contract()

    def test_contract_files_have_no_trailing_whitespace(self):
        """End both files with one line break and no spaces, whatever Claude returned."""
        self.assertEqual(contract.remove_trailing_whitespace("- a  \n\t\n  - b\r\n\n"), "- a\n\n  - b\n")
        for ending in ("", "\n", "  \n\n"):
            answer = json.dumps(dict(folder=FOLDER, criteria="A criterion" + ending, tests=TESTS.rstrip() + ending))
            raw = json.dumps(dict(subtype="success", is_error=False, result=answer))
            files = contract.parse_and_validate_contract_response(raw, "app")
            self.assertEqual(files, (FOLDER, "A criterion\n", TESTS.rstrip() + "\n"))

    def test_reject_tests_that_cleaning_would_change(self):
        """Refuse a multi-line string with spaces at a line end instead of changing what the test checks."""
        tests = TESTS + '\nTASKS = """task  \nnext"""\n'
        raw = json.dumps(
            dict(subtype="success", is_error=False, result=json.dumps(dict(folder=FOLDER, criteria="A", tests=tests)))
        )
        with self.assertRaisesRegex(RuntimeError, "spaces at the end of a line"):
            contract.parse_and_validate_contract_response(raw, "app")

    def test_reject_folders_outside_the_application(self):
        """Accept a contract folder of the application or one of its components, and nothing else."""
        for folder, accepted in (
            ("app/contract", True),
            ("app/web/contract", True),
            ("contract", False),
            ("pipeline/contract", False),
            ("app/../contract", False),
            ("app/backend/src/contract", False),
            ("app/backend/contract/", False),
            ("/app/contract", False),
            (".github/workflows", False),
        ):
            answer = json.dumps(dict(folder=folder, criteria="a", tests=TESTS))
            raw = json.dumps(dict(subtype="success", is_error=False, result=answer))
            if accepted:
                self.assertEqual(contract.parse_and_validate_contract_response(raw, "app")[0], folder)
            else:
                with self.assertRaises(RuntimeError):
                    contract.parse_and_validate_contract_response(raw, "app")

    def test_no_contract_reason_is_one_safe_line(self):
        """Keep the reason from starting a workflow command, notifying people or filling the issue."""
        answer = json.dumps(dict(no_contract="Only tools.\n::error::x @someone " + "y" * 600))
        raw = json.dumps(dict(subtype="success", is_error=False, result=answer))
        with self.assertRaises(contract.NoContractNeeded) as error:
            contract.parse_and_validate_contract_response(raw, "app")
        self.assertTrue(str(error.exception).startswith("Only tools. ::error::x someone yyy"))
        self.assertEqual(len(str(error.exception)), 500)

    def test_card_goes_on_without_a_contract(self):
        """Publish nothing, give the reason on the issue and move the card."""
        answer = contract.NoContractNeeded("It only changes the pipeline.")
        for moved_away in (False, True):
            github = Mock()
            github.find_pull.return_value = None
            github.read_file.return_value = None
            github.read_stage.return_value = "Backlog" if moved_away else "Contract"
            with (
                patch.dict(os.environ, ENV),
                patch("contract.run_contract_author", side_effect=answer),
                patch("contract.scan_contract_files_for_secrets") as scan,
                patch("contract.publish_contract_branch") as publish,
            ):
                if moved_away:
                    with self.assertRaisesRegex(RuntimeError, "Card moved"):
                        contract.open_contract_pull_request(github, 7, self.intent, {})
                    github.move_card.assert_not_called()
                    continue
                result = contract.open_contract_pull_request(github, 7, self.intent, {})
            self.assertEqual(result, "No contract needed: It only changes the pipeline.")
            github.move_card.assert_called_once_with(7, "Contract", "Ready for coding")
            self.assertIn("It only changes the pipeline.", github.repo.call_args.args[1]["body"])
            self.assertEqual({call.args[0] for call in github.repo.call_args_list}, {"issues/7/comments"})
            scan.assert_called_once()
            publish.assert_not_called()

    def test_reject_invalid_contracts(self):
        """Refuse model errors, extra output paths, syntax errors and absent tests."""
        for data in (
            dict(folder=FOLDER, criteria="a", tests="pass"),
            dict(folder=FOLDER, criteria="a", tests="def test_x("),
            dict(folder=FOLDER, criteria="a", tests=TESTS, extra="x"),
            dict(folder=FOLDER, criteria="", tests=TESTS),
            dict(criteria="a", tests=TESTS),
            dict(no_contract=" "),
            dict(no_contract="Not needed", folder=FOLDER, criteria="a", tests=TESTS),
        ):
            raw = json.dumps(dict(subtype="success", is_error=False, result=json.dumps(data)))
            with self.assertRaises(RuntimeError):
                contract.parse_and_validate_contract_response(raw, "app")
        for raw in ("", "{}", RESULT.replace("false", "true")):
            with self.assertRaises(RuntimeError):
                contract.parse_and_validate_contract_response(raw, "app")

    def test_driver_timeout(self):
        """Stop a stalled sandbox driver at the configured deadline."""
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, ENV):
            driver = Path(folder) / "stall.sh"
            driver.write_text("exec sleep 10\n")
            with patch.object(contract, "CONTRACT_AUTHOR_SCRIPT", driver):
                with self.assertRaises(subprocess.TimeoutExpired):
                    contract.run_contract_author(
                        Path(folder) / "workspace",
                        self.intent,
                        dict(model="test", timeout_seconds=0.1, app_folder="app"),
                    )

    def test_driver_failure_with_inherited_stdout(self):
        """Report a failed driver even when a background process keeps stdout open."""
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, ENV):
            workspace = Path(folder)
            driver = workspace / "fail.sh"
            driver.write_text("sleep 5 &\nexit 23\n")
            with patch.object(contract, "CONTRACT_AUTHOR_SCRIPT", driver):
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    contract.run_contract_author(
                        workspace, self.intent, dict(model="test", timeout_seconds=2, app_folder="app")
                    )
                self.assertEqual(failure.exception.returncode, 23)

    def test_simulated_sandbox_process(self):
        """Require sandbox-scoped credential setup before exec without stopping the VM."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "home"
            home.mkdir()
            workspace = root / "workspace"
            workspace.mkdir()
            sbx = root / "sbx"
            sbx.write_text("""#!/bin/bash
set -eu
test -z "${GH_TOKEN:-}"
test -z "${CLAUDE_CODE_OAUTH_TOKEN:-}"
if [[ $1 == login ]]; then
    test "$(cat)" = test
fi
if [[ $1 == stop || $1 == restart ]]; then exit 23; fi
if [[ $1 == secret && $2 == set ]]; then
    test "$3" = claude-subscription
    test "$4" = --sandbox
    test "$5" = contract-author
    touch "$HOME/bound"
fi
if [[ $1 == exec ]]; then test -f "$HOME/bound"; fi
if [[ $1 == exec && $2 == -w ]]; then
    test -s "$3/.contract-input/role.md"
    test -s "$3/.contract-input/intent.md"
    test -f "$3/docs/vision.md"
    test ! -e "$3/.git"
    cat "$HOME/response"
fi
""")
            sbx.chmod(0o700)
            (home / "response").write_text(RESULT)
            env = dict(ENV, PATH=f"{root}:{os.environ['PATH']}", GH_TOKEN="never-forward", HOME=str(home))
            with patch.dict(os.environ, env):
                result = contract.run_contract_author(workspace, self.intent, self.author)
            self.assertEqual(result, (FOLDER, "A criterion\n", TESTS + "\n"))

    def test_scan_failure_blocks_publication(self):
        """Do not publish if the scanner fails."""
        with (
            patch.dict(os.environ, ENV),
            patch("contract.run_contract_author", return_value=(FOLDER, "A", TESTS)),
            patch("contract.scan_contract_files_for_secrets", side_effect=RuntimeError("scan failed")),
            patch("contract.publish_contract_branch") as publish,
        ):
            with self.assertRaisesRegex(RuntimeError, "scan failed"):
                self.request_live_contract()
            publish.assert_not_called()

    def test_publish_and_resume(self):
        """Publish the three fixed paths and reuse the branch after a failed PR request."""
        github = Mock()
        github.find_pull.return_value = None
        github.read_stage.return_value = "Contract"
        github.read_file.return_value = None
        github.repo.side_effect = [
            {"id": 1},
            {"tree": {"sha": "base"}},
            {"sha": "tree"},
            {"sha": "commit"},
            {},
            TimeoutError(),
            {"number": 8},
        ]
        with (
            patch.dict(os.environ, ENV),
            patch("contract.run_contract_author", return_value=(FOLDER, "A", TESTS)) as run,
            patch("contract.scan_contract_files_for_secrets") as scan,
        ):
            with self.assertRaises(TimeoutError):
                contract.open_contract_pull_request(github, 7, self.intent, {})
            files = github.repo.call_args_list[2].args[1]["tree"]
            self.assertEqual(
                {entry["path"] for entry in files},
                {"changes/7/intent.md", f"{FOLDER}/7/criteria.md", f"{FOLDER}/7/test_acceptance.py"},
            )
            github.read_file.side_effect = [self.intent]
            contract.open_contract_pull_request(github, 7, self.intent, {})
            self.assertNotIn("draft", github.repo.call_args.args[1])
            scan.assert_called_once()
            run.assert_called_once()
            # The second call only opened the pull request, so it started no agent and added no comment.
            comments = [call.args for call in github.repo.call_args_list if "comments" in call.args[0]]
            self.assertEqual(len(comments), 1)

    def start_author(self, github):
        """Start a contract run that stops as soon as the agent has started, and return what it printed."""
        github.find_pull.return_value = None
        github.read_file.return_value = None
        output = io.StringIO()
        with (
            patch.dict(os.environ, ENV),
            patch("contract.run_contract_author", side_effect=InterruptedError("agent failed")) as run,
            redirect_stdout(output),
            self.assertRaisesRegex(InterruptedError, "agent failed"),
        ):
            github.attach_mock(run, "run_contract_author")
            contract.open_contract_pull_request(github, 7, self.intent, {})
        return output.getvalue()

    def test_comment_with_link_to_run(self):
        """Comment once before the agent starts, and leave the comment alone when the agent fails."""
        github = Mock()
        self.assertEqual(self.start_author(github), "")
        github.repo.assert_called_once()
        path, data = github.repo.call_args.args
        self.assertEqual(path, "issues/7/comments")
        self.assertIn("(https://github.com/a/b/actions/runs/42)", data["body"])
        calls = [name for name, *_ in github.mock_calls]
        self.assertLess(calls.index("repo"), calls.index("run_contract_author"))

    def test_failed_comment_does_not_stop_the_agent(self):
        """Warn in the run log and start the agent anyway."""
        github = Mock()
        github.repo.side_effect = TimeoutError("too slow")
        self.assertIn("::warning::Could not comment on #7: TimeoutError too slow", self.start_author(github))

    def test_no_comment_without_an_agent(self):
        """Stay silent when the contract pull request already exists."""
        github = Mock()
        contract.open_contract_pull_request(github, 7, self.intent, {})
        github.repo.assert_not_called()
