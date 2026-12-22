"""Run from the repository root: python3 -m unittest discover pipeline/judge"""

import unittest
from unittest import mock

import judge as j

SETTINGS = j.parse_settings(j.read_repository_file("pipeline.toml"))
RULES = j.parse_codeowners(j.read_repository_file(".github/CODEOWNERS"))


def changed_file(filename, lines=1, **more):
    """Return a changed file as GitHub lists it."""
    return {"filename": filename, "additions": lines, "deletions": 0, **more}


def classify(*files, from_fork=False):
    """Return the Verdict for these files, with the real settings and CODEOWNERS."""
    return j.classify_change(list(files), from_fork, SETTINGS, RULES)


class Verdicts(unittest.TestCase):
    def test_open_docs_are_low_risk(self):
        self.assertTrue(classify(changed_file("docs/development/setup.md")).low_risk)

    def test_one_other_file_makes_the_change_highest(self):
        self.assertFalse(classify(changed_file("docs/development/a.md"), changed_file("app/x.py")).low_risk)

    def test_unknown_paths_are_highest(self):
        for path in ("LICENSE", "new/thing", "docs-development/a.md", "x/docs/development/a.md"):
            self.assertFalse(classify(changed_file(path)).low_risk, path)

    def test_a_rename_counts_for_both_paths(self):
        moved = changed_file("docs/development/a.md", previous_filename="pipeline/judge/judge.py")
        self.assertFalse(classify(moved).low_risk)

    def test_a_deleted_file_counts(self):
        self.assertFalse(classify(changed_file("pipeline.toml", status="removed")).low_risk)

    def test_size_limit(self):
        limit = SETTINGS.max_changed_lines
        self.assertTrue(classify(changed_file("docs/development/a.md", limit)).low_risk)
        self.assertFalse(classify(changed_file("docs/development/a.md", limit + 1)).low_risk)

    def test_a_fork_is_highest(self):
        self.assertFalse(classify(changed_file("docs/development/a.md"), from_fork=True).low_risk)

    def test_no_files_is_an_error(self):
        with self.assertRaises(j.JudgeError):
            classify()

    def test_merged_pull_requests(self):
        forms = ".github/ISSUE_TEMPLATE/"
        merged = {
            1: [changed_file(forms + "bug.yml", 40), changed_file(forms + "change.yml", 32)],
            2: [changed_file(forms + "config.yml")],
            4: [changed_file("LICENSE", 202)],
            5: [changed_file(forms + "bug.yml"), changed_file(forms + "change.yml")],
        }
        for number, files in merged.items():
            self.assertFalse(classify(*files).low_risk, number)


class Codeowners(unittest.TestCase):
    def test_protected_paths_have_an_owner(self):
        for path in (
            ".github/CODEOWNERS",
            ".github/workflows/judge.yml",
            "pipeline/judge/judge.py",
            "pipeline.toml",
            "contract/7/criteria.md",
            "app/contract/a.md",
            "app/backend/contract/tests/a.py",
            "AGENTS.md",
            "CLAUDE.md",
            "app/web/AGENTS.md",
            ".claude/settings.json",
            "app/.claude/settings.json",
            ".agents/skills/a/SKILL.md",
            "docs/vision.md",
            "docs/development/AGENTS.md",
            "docs/reference/CLAUDE.md",
            "docs/operations/.claude/settings.json",
        ):
            self.assertTrue(j.find_owners(path, RULES), path)

    def test_open_paths_have_no_owner(self):
        for path in ("docs/development/a.md", "app/backend/src/contract.py", "my-pipeline/a", "README.md"):
            self.assertFalse(j.find_owners(path, RULES), path)

    def test_the_last_line_wins(self):
        rules = j.parse_codeowners("/docs/ @a\n/docs/open/\n")
        self.assertEqual(j.find_owners("docs/a", rules), ("@a",))
        self.assertEqual(j.find_owners("docs/open/a", rules), ())

    def test_other_patterns_are_errors(self):
        for line in (
            "* @a",
            "*.py @a",
            "/a/*/b @a",
            "docs/open/ @a",
            "!/a/ @a",
            "/a[b]/ @a",
            "**/a @a",
            "/a/ a@example.com",
            "/a/ @a # note",
        ):
            with self.assertRaises(j.JudgeError, msg=line):
                j.parse_codeowners(line)


class SettingsFile(unittest.TestCase):
    def test_wrong_settings_are_errors(self):
        good = 'version = 1\n[risk]\nlow_risk_folders = ["docs/"]\nmax_changed_lines = 5\n'
        j.parse_settings(good)
        for old, new in (
            ("version = 1", "version = 2"),
            ('"docs/"', '"docs"'),
            ('"docs/"', '"/docs/"'),
            ('"docs/"', '"../"'),
            ('"docs/"', '""'),
            ('["docs/"]', '"docs/"'),
            ("= 5", "= true"),
            ("= 5", "= -1"),
            ("= 5", '= "5"'),
            ("max_changed_lines = 5", ""),
            ("= 5", "= 5\nmode = 1"),
            ("[risk]", "[risk"),
        ):
            with self.assertRaises(j.JudgeError, msg=new):
                j.parse_settings(good.replace(old, new))


class Comments(unittest.TestCase):
    def test_file_names_cannot_break_out_of_the_code_format(self):
        text = j.build_comment_text(classify(changed_file("a`\n@someone <!-- `b")), "abc", "https://example.com")
        self.assertIn("`a??@someone <!-- ?b`", text)

    def test_long_lists_are_cut(self):
        text = j.build_comment_text(classify(*(changed_file(f"f{n}") for n in range(12))), "abc", "https://example.com")
        self.assertIn("and 2 more", text)


class FakeGitHub:
    """A GitHub that answers from fixed data and records what the judge sends."""

    def __init__(self, files, head="abc", after="abc", count=None, base="main", fail_on=None, status="none"):
        """Set up the answers; `head` and `after` are the commits of the two reads of the pull request."""
        self.files, self.heads, self.base, self.fail_on = files, iter([head, after]), base, fail_on
        self.count = len(files) if count is None else count
        self.sent = []
        self.status = status  # the `policy` status that GitHub holds for the commit

    def get_pull_request(self, number):
        """Return a pull request at the next commit in the list."""
        repo = {"id": 1, "default_branch": "main"}
        return {
            "head": {"sha": next(self.heads), "repo": repo},
            "base": {"ref": self.base, "repo": repo},
            "changed_files": self.count,
        }

    def list_changed_files(self, number, expected_count):
        """Return the files through the real client's paging, with a fake request."""
        client = j.GitHubClient("owner/repo", "token")
        client._request = lambda method, path: self.fail("files") or self.page(path)
        return client.list_changed_files(number, expected_count)

    def page(self, path):
        """Return the page of files that `path` asks for."""
        number = int(path.rsplit("=", 1)[1])
        return self.files[(number - 1) * 100 : number * 100]

    def post_comment(self, number, text):
        """Record the comment."""
        self.fail("comments")
        self.sent.append(f"issues/{number}/comments")

    def set_policy_status(self, sha, state, description, run_url):
        """Record the status, unless writing this state is the call that should fail."""
        self.fail(f"status {state}")
        self.status = state
        self.sent.append(f"statuses/{sha} {state}")

    def fail(self, call):
        """Raise an error if this call is the one that should fail."""
        if self.fail_on == call:
            raise OSError("no answer")


class Runs(unittest.TestCase):
    """The whole run against a fake GitHub."""

    def run_judge(self, files, **problem):
        """Run the judge and return the exit code and what it sent."""
        github = FakeGitHub(files, **problem)
        with mock.patch("builtins.print"):
            code = j.judge_and_set_status(github, 7, "abc", "https://example.com")
        return code, github.sent

    def test_the_comment_comes_before_the_green_status(self):
        for count in (1, 100, 101, 250):
            code, sent = self.run_judge([changed_file(f"docs/development/{n}") for n in range(count)])
            self.assertEqual(code, 0)
            self.assertEqual(sent, ["statuses/abc pending", "issues/7/comments", "statuses/abc success"])

    def test_every_problem_gives_an_error_status(self):
        one = [changed_file("a")]
        for problem in (
            {"head": "new"},
            {"after": "new"},
            {"count": 2},
            {"count": 3001},
            {"base": "other"},
            {"fail_on": "files"},
            {"fail_on": "comments"},
        ):
            code, sent = self.run_judge(one, **problem)
            self.assertEqual(code, 1, problem)
            self.assertEqual(sent, ["statuses/abc pending", "statuses/abc error"], problem)

    def test_a_failed_final_status_on_a_green_commit_leaves_it_blocked(self):
        """A rerun on a green commit sets pending; if the final write fails, pending stays and the run fails."""
        github = FakeGitHub([changed_file("a")], fail_on="status success", status="success")
        with mock.patch("builtins.print"), self.assertRaises(OSError):
            j.judge_and_set_status(github, 7, "abc", "https://example.com")
        self.assertEqual(github.status, "pending")
        self.assertEqual(github.sent, ["statuses/abc pending", "issues/7/comments"])

    def test_a_failed_pending_status_still_tries_the_error_status(self):
        """If pending cannot be set, the judge does not judge, and tries to set error."""
        github = FakeGitHub([changed_file("a")], fail_on="status pending", status="success")
        with mock.patch("builtins.print"):
            self.assertEqual(j.judge_and_set_status(github, 7, "abc", "https://example.com"), 1)
        self.assertEqual(github.sent, ["statuses/abc error"])


if __name__ == "__main__":
    unittest.main()
