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
        cases = [("secret <!-- hidden", comment),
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
                 ("```![secret]```", image)]
        for code in (0x00, 0x0B, 0x1B, 0x7F, 0x85, 0x00AD, 0x200B, 0x200C, 0x202E, 0x2066, 0xFEFF,
                     0xE000, 0xE0041, 0xE0100, 0xE01EF, 0x115F, 0x1160, 0x3164, 0xFFA0):
            cases.append((f"secret{chr(code)}", f"the invisible or control character U+{code:04X}. Remove it."))
        for text, problem in cases:
            with self.subTest(text=ascii(text)):
                self.assert_refused(text, NORMAL_BODY, f"Issue title contains {problem}")
                self.assert_refused("Title", f"first\n{text}\nlast", f"Issue body line 2 contains {problem}")

    def test_line_numbers_count_normalized_line_endings(self):
        """Count CRLF and CR as one line break each."""
        self.assert_refused("Title", "one\r\ntwo\rthree\r\n<!--",
                            "Issue body line 4 contains an HTML comment. Remove it.")

    def test_allowed_content(self):
        """Accept inline links, details sections, tabs and emoji."""
        allowed = ("[a link](https://example.com)\n"
                   "<details>\n<summary>More</summary>\n\tindented\n</details>\n"
                   "\U0001f469\u200d\U0001f4bb \u2764\ufe0f\n"
                   "- [ ] A task: with a colon\n"
                   "See [1]: not at the start of the line")
        body = NORMAL_BODY.replace("An example", allowed, 1)
        intent = launch.format_validated_intent(dict(title="Title \u2764\ufe0f", body=body))
        self.assertEqual(intent, f"# Title \u2764\ufe0f\n\n{body}\n")
