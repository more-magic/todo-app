"""Exercise the launcher against an in-memory project, including interrupted requests."""

import io
import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import launch
from github import IssueRefused

BODY = "\r\n".join(
    f"### {heading}\r\n\r\n{'Backend' if heading == 'Part' else 'An example'}\r\n" for heading in launch.HEADINGS
)
NORMAL_BODY = BODY.replace("\r\n", "\n")


class Project:
    """Keep observable GitHub state between invocations."""

    def __init__(self, settings):
        """Start with one eligible issue."""
        self.issue = dict(
            number=7, title="Example", body=BODY, state="open", user={"login": settings["maintainer"]}, labels=[]
        )
        self.column = "Ready for contract"
        self.files = {}
        self.pulls = {}
        self.contract_pull = None

    def repo(self, path, data=None):
        """Read the current issue or pull request by number, or accept a comment."""
        if path == "issues/7/comments":
            return {"id": 1}
        if path == "pulls/10":
            return self.contract_pull
        assert path == "issues/7"
        return self.issue

    def read_stage(self, number):
        """Read the current column."""
        return self.column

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
        self.project.contract_pull = dict(
            merged=True,
            base=dict(ref="main", repo=dict(id=1)),
            user=dict(login=self.settings["writer"]),
            head=dict(ref="agent/contract-7", repo=dict(id=2)),
        )
        self.project.pulls["agent/contract-7"] = dict(number=10, merged_at="today")
        self.assertEqual(launch.advance_merged_contract(self.project, self.config, 10), "Unrelated pull request")
        self.project.contract_pull["head"]["repo"]["id"] = 1
        self.assertEqual(launch.advance_merged_contract(self.project, self.config, 10), "Ready for coding")
        self.assertIn("already", launch.advance_merged_contract(self.project, self.config, 10))

    def test_invalid_scenario_arguments(self):
        """Reject missing or invalid targets before contacting GitHub."""
        with patch("sys.stderr"):
            for args in (
                ["select", "--moved", "0"],
                ["issue-closed"],
                ["run", "--role", "contract_author", "--issue", "0"],
                ["resume", "--pr", "1"],
                ["contract-merged", "--issue", "1"],
                ["start"],
            ):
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
        self.assertEqual(intent, "# Title\n\n" + body.replace("\r\n", "\n").rstrip("\n") + "\n")

    def test_intent_has_no_trailing_whitespace(self):
        """Freeze the same text whether or not the issue has spaces or line breaks at its line ends."""
        body = BODY.replace("\r\n", "\n").rstrip("\n")
        for ending in ("", "\n", "\r\n\r\n", "  \n \n"):
            spaced = body.replace("An example", "An example  ") + ending
            intent = launch.format_validated_intent(dict(title="Title", body=spaced))
            self.assertEqual(intent, f"# Title\n\n{body}\n")

    def test_optional_bug_field_cannot_fill_in_for_examples(self):
        """Reject empty examples even when the optional bug field has content."""
        body = BODY.rsplit("An example", 1)[0] + "### Caused by\n#9"
        with self.assertRaisesRegex(ValueError, "Confirmed examples"):
            launch.format_validated_intent(dict(title="Title", body=body))

    def assert_refused(self, title, body, message):
        """Expect the whole error message, so no issue text can be part of it."""
        with self.assertRaises(ValueError) as error:
            launch.format_validated_intent(dict(title=title, body=body))
        self.assertEqual(str(error.exception), message)

    def test_hidden_content_and_images_in_title_and_body(self):
        """Name the kind and line of every refused construct."""
        comment = "an HTML comment. Remove it."
        definition = "a link reference definition. Use inline links."
        image = "an image. Images are not supported yet, so describe it in words."
        cases = [
            ("secret <!-- hidden", comment),
            ("[//]: # (secret)", definition),
            ("   [secret]: https://example.com", definition),
            ("> [//]: # (secret)", definition),
            ("- [secret]: hidden", definition),
            ("1. > [secret]: hidden", definition),
            ("    [secret]: hidden", definition),
            ("![secret](a.png)", image),
            ('<img src="secret.png">', image),
            ("<PICTURE>", image),
            ("secret <Svg/>", image),
            ("<video", image),
            ("```![secret]```", image),
        ]
        for code in (
            0x00,
            0x0B,
            0x1B,
            0x7F,
            0x85,
            0x00AD,
            0x200B,
            0x200C,
            0x202E,
            0x2066,
            0xFEFF,
            0xE000,
            0xE0041,
            0xE0100,
            0xE01EF,
            0x115F,
            0x1160,
            0x3164,
            0xFFA0,
        ):
            cases.append((f"secret{chr(code)}", f"the invisible or control character U+{code:04X}. Remove it."))
        for text, problem in cases:
            with self.subTest(text=ascii(text)):
                self.assert_refused(text, NORMAL_BODY, f"Issue title contains {problem}")
                self.assert_refused("Title", f"first\n{text}\nlast", f"Issue body line 2 contains {problem}")

    def test_line_numbers_count_normalized_line_endings(self):
        """Count CRLF and CR as one line break each."""
        self.assert_refused(
            "Title", "one\r\ntwo\rthree\r\n<!--", "Issue body line 4 contains an HTML comment. Remove it."
        )

    def test_allowed_content(self):
        """Accept inline links, details sections, tabs and emoji."""
        allowed = (
            "[a link](https://example.com)\n"
            "<details>\n<summary>More</summary>\n\tindented\n</details>\n"
            "\U0001f469\u200d\U0001f4bb \u2764\ufe0f\n"
            "- [ ] A task: with a colon\n"
            "See [1]: not at the start of the line"
        )
        body = NORMAL_BODY.replace("An example", allowed, 1)
        intent = launch.format_validated_intent(dict(title="Title \u2764\ufe0f", body=body))
        self.assertEqual(intent, "# Title \u2764\ufe0f\n\n" + body.rstrip("\n") + "\n")


class SelectionTests(unittest.TestCase):
    """Check which card is taken next."""

    def setUp(self):
        """Prepare a board where every waiting issue is approved."""
        self.config = dict(contracts=dict(Backend="app/backend/contract"), roles=dict(contract_author=dict(live=True)))
        self.cards = [self.card(5, stage="Contract"), self.card(9), self.card(7)]
        self.refused = {}
        self.project = Project(dict(maintainer="owner"))
        self.project.read_queue = lambda: self.cards
        self.project.read_approved_issue = self.read_approved_issue
        self.log = io.StringIO()

    def card(self, number, stage="Ready for contract", blockers=()):
        """Describe one card on the board."""
        return dict(number=number, stage=stage, blockers=list(blockers))

    def read_approved_issue(self, number, stage):
        """Return a valid issue unless the test refuses it."""
        if number in self.refused:
            raise self.refused[number]
        return dict(number=number, title="Example", body=BODY)

    def select(self, moved=None):
        """Select a card and collect what the launcher printed."""
        with redirect_stdout(self.log):
            return launch.select_next_card(self.project, self.config, moved)

    def test_topmost_ready_card_wins_over_the_moved_card(self):
        """Follow the board order, not the order of the moves."""
        self.assertEqual(self.select(moved=7), (9, "contract_author"))

    def test_blocked_card_waits_in_place(self):
        """Take the next card and explain why the first one waits."""
        self.cards[1]["blockers"] = ["#3"]
        self.assertEqual(self.select(moved=9), (7, "contract_author"))
        self.assertIn("#9 waits for #3", self.log.getvalue())

    def test_refused_card_does_not_hold_up_the_queue(self):
        """Skip a card that needs attention, with a warning."""
        self.refused[9] = IssueRefused("not approved")
        self.assertEqual(self.select(), (7, "contract_author"))
        self.assertIn("#9 was not started: not approved", self.log.getvalue())

    def test_refused_move_fails_visibly(self):
        """Fail the run that the person's own move started, also when another card is ready."""
        self.refused[7] = IssueRefused("not approved")
        with self.assertRaisesRegex(IssueRefused, "not approved"):
            self.select(moved=7)

    def test_changed_frozen_intent_is_skipped(self):
        """Do not select a card that the run itself would refuse."""
        self.project.files["agent/intent-9"] = {"changes/9/intent.md": "older text"}
        self.assertEqual(self.select(), (7, "contract_author"))

    def test_other_errors_stop_the_selection(self):
        """Do not mistake a GitHub failure for a refused issue."""
        self.refused[9] = RuntimeError("Cannot read card")
        with self.assertRaisesRegex(RuntimeError, "Cannot read"):
            self.select()

    def test_nothing_to_do(self):
        """Select nothing from an empty stage or for a disabled role."""
        self.config["roles"]["contract_author"]["live"] = False
        self.assertIsNone(self.select())
        self.config["roles"]["contract_author"]["live"] = True
        self.cards = self.cards[:1]
        self.assertIsNone(self.select())

    def test_selection_is_written_for_the_next_step(self):
        """Write the issue and role only when a card was selected."""
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "output"
            output.touch()
            args = launch.parse_arguments(["select"])
            with patch.dict(os.environ, GITHUB_OUTPUT=str(output)):
                launch.run_scenario(self.project, self.config, args, "anyone")
                self.assertEqual(output.read_text(), "issue=9\nrole=contract_author\n")
                self.cards = []
                self.assertEqual(launch.run_scenario(self.project, self.config, args, "anyone"), "No card is ready")
            self.assertEqual(output.read_text(), "issue=9\nrole=contract_author\n")

    def test_only_listed_parts_get_a_contract(self):
        """Refuse a pipeline issue before anything is written, and ignore a part named in another answer."""
        with self.assertRaisesRegex(IssueRefused, "gets no contract. Only these do: Backend"):
            self.project.issue["body"] = BODY.replace("Backend", "Pipeline").replace("An example", "Backend")
            launch.choose_contract_folder(self.config, launch.format_validated_intent(self.project.issue))
        self.project.issue["body"] = BODY
        intent = launch.format_validated_intent(self.project.issue)
        self.assertEqual(launch.choose_contract_folder(self.config, intent), "app/backend/contract")

    def test_new_issue_goes_to_the_backlog(self):
        """Set the first stage only on an open issue that has none."""
        args = launch.parse_arguments(["issue-opened", "--issue", "7"])
        launch.run_scenario(self.project, self.config, args, "anyone")
        self.assertEqual(self.project.column, "Ready for contract")
        self.project.column = None
        self.project.issue["state"] = "closed"
        launch.run_scenario(self.project, self.config, args, "anyone")
        self.assertIsNone(self.project.column)
        self.project.issue["state"] = "open"
        self.assertEqual(launch.run_scenario(self.project, self.config, args, "anyone"), "Backlog")
        self.assertEqual(self.project.column, "Backlog")

    def test_new_issue_closed_during_the_move(self):
        """Do not leave an issue in the backlog that was closed before it had a stage."""
        self.project.column = None
        move_card = self.project.move_card

        def close_issue_and_move_card(*move):
            self.project.issue["state"] = "closed"
            move_card(*move)

        with patch.object(self.project, "move_card", side_effect=close_issue_and_move_card):
            self.assertEqual(launch.put_new_issue_into_backlog(self.project, 7), "Done")
        self.assertEqual(self.project.column, "Done")

    def test_closed_issue_moves_to_done(self):
        """Move only an issue that is still closed and has a stage."""
        args = launch.parse_arguments(["issue-closed", "--issue", "7"])
        launch.run_scenario(self.project, self.config, args, "anyone")
        self.assertEqual(self.project.column, "Ready for contract")
        self.project.issue["state"] = "closed"
        for _ in range(2):
            self.assertEqual(launch.run_scenario(self.project, self.config, args, "anyone"), "Done")
            self.assertEqual(self.project.column, "Done")
        self.project.column = None
        launch.run_scenario(self.project, self.config, args, "anyone")
        self.assertIsNone(self.project.column)
