"""Run from the repository root: python3 -m unittest discover pipeline/judge"""

import os
import unittest
from unittest import mock

import judge as j

SETTINGS = j.read_settings((j.ROOT / "pipeline.toml").read_text(encoding="utf-8"))
RULES = j.read_codeowners((j.ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))


def changed(filename, lines=1, **more):
    return {"filename": filename, "additions": lines, "deletions": 0, **more}


def verdict(*files, from_fork=False):
    return j.judge(list(files), from_fork, SETTINGS, RULES)


class Verdicts(unittest.TestCase):
    def test_open_docs_are_low_risk(self):
        self.assertTrue(verdict(changed("docs/development/setup.md")).low_risk)

    def test_one_other_file_makes_the_change_highest(self):
        self.assertFalse(verdict(changed("docs/development/a.md"), changed("app/x.py")).low_risk)

    def test_unknown_paths_are_highest(self):
        for path in ("LICENSE", "new/thing", "docs-development/a.md", "x/docs/development/a.md"):
            self.assertFalse(verdict(changed(path)).low_risk, path)

    def test_a_rename_counts_for_both_paths(self):
        moved = changed("docs/development/a.md", previous_filename="pipeline/judge/judge.py")
        self.assertFalse(verdict(moved).low_risk)

    def test_a_deleted_file_counts(self):
        self.assertFalse(verdict(changed("pipeline.toml", status="removed")).low_risk)

    def test_size_limit(self):
        limit = SETTINGS.max_changed_lines
        self.assertTrue(verdict(changed("docs/development/a.md", limit)).low_risk)
        self.assertFalse(verdict(changed("docs/development/a.md", limit + 1)).low_risk)

    def test_a_fork_is_highest(self):
        self.assertFalse(verdict(changed("docs/development/a.md"), from_fork=True).low_risk)

    def test_no_files_is_an_error(self):
        with self.assertRaises(j.JudgeError):
            verdict()

    def test_merged_pull_requests(self):
        forms = ".github/ISSUE_TEMPLATE/"
        merged = {
            1: [changed(forms + "bug.yml", 40), changed(forms + "change.yml", 32)],
            2: [changed(forms + "config.yml")],
            4: [changed("LICENSE", 202)],
            5: [changed(forms + "bug.yml"), changed(forms + "change.yml")],
        }
        for number, files in merged.items():
            self.assertFalse(verdict(*files).low_risk, number)


class Codeowners(unittest.TestCase):
    def test_protected_paths_have_an_owner(self):
        for path in (
            ".github/CODEOWNERS", ".github/workflows/judge.yml", "pipeline/judge/judge.py",
            "pipeline.toml", "app/contract/a.md", "app/backend/contract/tests/a.py",
            "AGENTS.md", "CLAUDE.md", "app/web/AGENTS.md", ".claude/settings.json",
            "app/.claude/settings.json", "docs/vision.md",
            "docs/development/AGENTS.md", "docs/reference/CLAUDE.md",
            "docs/operations/.claude/settings.json",
        ):
            self.assertTrue(j.owners_of(path, RULES), path)

    def test_open_paths_have_no_owner(self):
        for path in ("docs/development/a.md", "app/backend/src/contract.py", "my-pipeline/a", "README.md"):
            self.assertFalse(j.owners_of(path, RULES), path)

    def test_the_last_line_wins(self):
        rules = j.read_codeowners("/docs/ @a\n/docs/open/\n")
        self.assertEqual(j.owners_of("docs/a", rules), ("@a",))
        self.assertEqual(j.owners_of("docs/open/a", rules), ())

    def test_other_patterns_are_errors(self):
        for line in ("* @a", "*.py @a", "/a/*/b @a", "docs/open/ @a", "!/a/ @a", "/a[b]/ @a",
                     "**/a @a", "/a/ a@example.com", "/a/ @a # note"):
            with self.assertRaises(j.JudgeError, msg=line):
                j.read_codeowners(line)


class SettingsFile(unittest.TestCase):
    def test_wrong_settings_are_errors(self):
        good = 'version = 1\n[risk]\nlow_risk_folders = ["docs/"]\nmax_changed_lines = 5\n'
        j.read_settings(good)
        for old, new in (
            ("version = 1", "version = 2"), ('"docs/"', '"docs"'), ('"docs/"', '"/docs/"'),
            ('"docs/"', '"../"'), ('"docs/"', '""'), ('["docs/"]', '"docs/"'),
            ("= 5", "= true"), ("= 5", "= -1"), ("= 5", '= "5"'),
            ("max_changed_lines = 5", ""), ("= 5", "= 5\nmode = 1"), ("[risk]", "[risk"),
        ):
            with self.assertRaises(j.JudgeError, msg=new):
                j.read_settings(good.replace(old, new))


class Comments(unittest.TestCase):
    def test_file_names_cannot_break_out_of_the_code_format(self):
        text = j.comment(verdict(changed("a`\n@someone <!-- `b")), "abc", "https://example.com")
        self.assertIn("`a??@someone <!-- ?b`", text)

    def test_long_lists_are_cut(self):
        text = j.comment(verdict(*(changed(f"f{n}") for n in range(12))), "abc", "https://example.com")
        self.assertIn("and 2 more", text)


class Runs(unittest.TestCase):
    """The whole program against a fake GitHub."""

    def run_judge(self, files, head="abc", after="abc", count=None, base="main", fail_on=None):
        heads, sent = iter([head, after]), []

        def github(method, path, data=None):
            if fail_on and fail_on in path:
                raise OSError("no answer")
            if method == "POST":
                sent.append((path, data))
            elif "/files" in path:
                page = int(path.rsplit("=", 1)[1])
                return files[(page - 1) * 100:page * 100]
            else:
                repo = {"id": 1, "default_branch": "main"}
                return {"head": {"sha": next(heads), "repo": repo}, "base": {"ref": base, "repo": repo},
                        "changed_files": len(files) if count is None else count}

        variables = {"HEAD_SHA": "abc", "PR_NUMBER": "7", "RUN_URL": "https://example.com"}
        with mock.patch.object(j, "github", github), mock.patch.dict(os.environ, variables), \
                mock.patch("builtins.print"):
            code = j.main()
        return code, sent

    def test_the_comment_comes_before_the_green_status(self):
        for count in (1, 100, 101, 250):
            code, sent = self.run_judge([changed(f"docs/development/{n}") for n in range(count)])
            self.assertEqual(code, 0)
            self.assertEqual([path for path, _ in sent], ["issues/7/comments", "statuses/abc"])
            self.assertEqual(sent[1][1]["state"], "success")

    def test_every_problem_gives_an_error_status(self):
        one = [changed("a")]
        for problem in (
            {"head": "new"}, {"after": "new"}, {"count": 2}, {"count": 3001}, {"base": "other"},
            {"fail_on": "files"}, {"fail_on": "comments"},
        ):
            code, sent = self.run_judge(one, **problem)
            self.assertEqual(code, 1, problem)
            self.assertEqual([(p, d["state"]) for p, d in sent if "status" in p],
                             [("statuses/abc", "error")], problem)


if __name__ == "__main__":
    unittest.main()
