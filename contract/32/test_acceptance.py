"""Acceptance tests for the launcher's run-link comment. Run from the repository root."""

import io
import os
import re
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path.cwd()
LAUNCHER = ROOT / "pipeline" / "launcher"
sys.path.insert(0, str(LAUNCHER))

import launch  # noqa: E402
from github import IssueRefused  # noqa: E402

REPOSITORY = "more-magic/todo-app"
RUN = "51186319053"
KNOWN = {"read_stage", "start_branch", "read_file", "create_file", "move_card", "read_card", "find_pull", "repo"}
CONFIG = {
    "launcher": {"maintainer": "maintainer", "writer": "writer"},
    "roles": {"contract_author": {"live": True, "model": "some-model", "timeout_seconds": 60}},
}


def run_url(run=RUN):
    return f"https://github.com/{REPOSITORY}/actions/runs/{run}"


def strings_and_numbers(value):
    if isinstance(value, dict):
        for item in list(value.keys()) + list(value.values()):
            yield from strings_and_numbers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings_and_numbers(item)
    else:
        yield value


class FakeGitHub:
    """Record every call. Any method that is not a known one counts as a possible comment call."""

    def __init__(self, stage, fail_comment=False):
        self.repository = REPOSITORY
        self.stage = stage
        self.fail_comment = fail_comment
        self.events = []
        self.comments = []
        self.calls = []

    def _comment(self, name, args, kwargs):
        self.calls.append((name, args, kwargs))
        self.events.append("comment")
        self.comments.append((name, args, kwargs))
        if self.fail_comment:
            raise HTTPError("https://api.github.com/x", 403, "Forbidden", {}, None)
        return {"id": 1, "html_url": "https://example.invalid/comment"}

    def read_stage(self, number):
        return self.stage

    def read_card(self, number):
        return self.stage, "node", None

    def start_branch(self, branch):
        pass

    def read_file(self, branch, path):
        return "intent text" if self.stage == "Contract" else None

    def create_file(self, *args, **kwargs):
        self.events.append("write")

    def find_pull(self, branch):
        return None

    def move_card(self, number, expected, target):
        self.events.append(f"move:{target}")

    def repo(self, path, data=None, method=None):
        if "comment" in path:
            return self._comment("repo", (path, data, method), {})
        if method in ("PATCH", "DELETE"):
            self.calls.append(("repo", (path, data, method), {}))
            self.events.append("edit")
            return {}
        return {"state": "open", "title": "T", "body": "B"}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            if "comment" in name.lower():
                return self._comment(name, args, kwargs)
            self.calls.append((name, args, kwargs))
            if any(word in name.lower() for word in ("update", "edit", "delete")):
                self.events.append("edit")
            return None

        return call


def comment_text(call):
    return " ".join(str(item) for item in strings_and_numbers(call) if isinstance(item, str))


def targets_issue(call, number):
    items = list(strings_and_numbers(call))
    return any(isinstance(i, str) and f"issues/{number}/" in i for i in items) or any(
        i == number and not isinstance(i, bool) for i in items if isinstance(i, int)
    )


def links_to(call, run):
    return re.search(re.escape(run_url(run)) + r"(?![0-9A-Za-z])", comment_text(call)) is not None


def run_launcher(github, number=30, run=RUN, actor="maintainer", agent=None):
    """Call run_live_role with the agent replaced by a stub. Return (result, output, error)."""

    def stub(gh, issue_number, intent, settings):
        github.events.append("agent")
        if agent is not None:
            raise agent
        return "Opened contract draft #1"

    env = {
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": REPOSITORY,
        "GITHUB_RUN_ID": run,
        "GITHUB_RUN_ATTEMPT": "1",
    }
    out = io.StringIO()
    result = error = None
    with (
        patch.dict(os.environ, env),
        patch.object(launch, "create_draft_contract_pull_request", stub),
        patch.object(launch, "read_and_validate_approved_intent", lambda gh, n, stage: "intent text"),
        patch.object(launch, "format_validated_intent", lambda issue: "intent text"),
        redirect_stdout(out),
        redirect_stderr(out),
    ):
        try:
            result = launch.run_live_role(github, CONFIG, number, "contract_author", actor)
        except Exception as exc:  # noqa: BLE001
            error = exc
    return result, out.getvalue(), error


class RunLinkCommentTests(unittest.TestCase):
    def test_01_ready_card_gets_comment_with_run_link(self):
        github = FakeGitHub("Ready for contract")
        _, _, error = run_launcher(github)
        self.assertIsNone(error)
        self.assertEqual(len(github.comments), 1, "expected exactly one comment on the issue when the run starts")
        call = github.comments[0]
        self.assertTrue(targets_issue(call, 30), f"comment is not aimed at issue 30: {call}")
        self.assertTrue(links_to(call, RUN), f"comment lacks the link {run_url()}: {call}")

    def test_02_comment_comes_after_move_and_before_agent(self):
        github = FakeGitHub("Ready for contract")
        run_launcher(github)
        events = github.events
        self.assertIn("comment", events, "no comment was posted")
        self.assertIn("move:Contract", events)
        self.assertIn("agent", events)
        self.assertLess(events.index("move:Contract"), events.index("comment"), f"order was {events}")
        self.assertLess(events.index("comment"), events.index("agent"), f"order was {events}")

    def test_03_each_run_posts_its_own_comment(self):
        first = FakeGitHub("Ready for contract")
        run_launcher(first, run=RUN)
        second = FakeGitHub("Contract")
        _, _, error = run_launcher(second, run="51186319999")
        self.assertIsNone(error)
        self.assertEqual(len(first.comments), 1, "first run posted no comment")
        self.assertEqual(len(second.comments), 1, "a resume of a Contract issue posted no comment")
        self.assertTrue(links_to(first.comments[0], RUN))
        self.assertFalse(links_to(first.comments[0], "51186319999"))
        self.assertTrue(links_to(second.comments[0], "51186319999"))
        self.assertFalse(links_to(second.comments[0], RUN))

    def test_04_comment_says_started_and_is_not_changed_after_failure(self):
        github = FakeGitHub("Ready for contract")
        _, _, error = run_launcher(github, agent=RuntimeError("agent failed"))
        self.assertIsNotNone(error, "the agent failure must still surface")
        self.assertEqual(str(error), "agent failed")
        self.assertEqual(len(github.comments), 1, "the comment must be posted before the agent runs")
        self.assertIn("start", comment_text(github.comments[0]).lower(), "comment should say a run was started")
        self.assertNotIn("edit", github.events, "the comment must not be edited or deleted")

    def test_05_failed_post_gives_warning_and_continues(self):
        github = FakeGitHub("Ready for contract", fail_comment=True)
        result, output, error = run_launcher(github)
        self.assertIsNone(error, f"a failed comment must not stop the launcher: {error!r}")
        self.assertIn("comment", github.events, "no attempt was made to post a comment")
        self.assertIn("agent", github.events, "the agent did not start after the comment failed")
        self.assertEqual(result, "Opened contract draft #1")
        self.assertIn("::warning::", output, "no warning in the run log")

    def test_06_refused_card_gets_no_comment(self):
        github = FakeGitHub("Ready for contract")

        def refuse(gh, number, stage):
            raise IssueRefused("not approved")

        with patch.object(launch, "read_and_validate_approved_intent", refuse):
            env = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": REPOSITORY, "GITHUB_RUN_ID": RUN}
            with patch.dict(os.environ, env), self.assertRaises(IssueRefused):
                launch.run_live_role(github, CONFIG, 30, "contract_author", "maintainer")
        self.assertEqual(github.comments, [], "a refused issue got a comment")
        self.assertNotIn("agent", github.events)
        outsider = FakeGitHub("Contract")
        result, _, error = run_launcher(outsider, actor="someone-else")
        self.assertIsNone(error)
        self.assertEqual(result, "Only the maintainer can resume work")
        self.assertEqual(outsider.comments, [], "a refused resume got a comment")

    def test_07_only_the_taken_issue_gets_the_comment(self):
        closed = FakeGitHub("Backlog")
        closed.repo = lambda path, data=None, method=None: (
            closed._comment("repo", (path, data, method), {}) if "comment" in path else {"state": "closed"}
        )
        out = io.StringIO()
        args = launch.parse_arguments(["issue-closed", "--issue", "29"])
        with redirect_stdout(out):
            launch.run_scenario(closed, CONFIG, args, "maintainer")
        self.assertEqual(closed.comments, [], "closing issue A must not comment on it")
        taken = FakeGitHub("Ready for contract")
        _, _, error = run_launcher(taken, number=30)
        self.assertIsNone(error)
        self.assertEqual(len(taken.comments), 1)
        self.assertTrue(targets_issue(taken.comments[0], 30))
        self.assertFalse(targets_issue(taken.comments[0], 29), "comment must not target issue A")

    def test_08_readme_describes_the_comment(self):
        text = (LAUNCHER / "README.md").read_text()
        paragraphs = [p.lower() for p in re.split(r"\n\s*\n", text)]
        described = [p for p in paragraphs if "comment" in p and "link" in p and "run" in p and "start" in p]
        self.assertTrue(described, "README does not say the launcher comments with a run link when work starts")
        self.assertTrue(
            any("comment" in p and "warning" in p for p in paragraphs),
            "README does not say that a failed comment only gives a warning",
        )
        self.assertTrue(
            any("comment" in p and ("each run" in p or "every run" in p or "new comment" in p) for p in paragraphs),
            "README does not say that each run adds its own comment",
        )


if __name__ == "__main__":
    unittest.main()
