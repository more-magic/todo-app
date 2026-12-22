"""Tests for adr.py, run with: python3 -m unittest discover pipeline/adr"""

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

import adr

SECTIONS = (
    "## Context\n\nWhy.\n\n## Decision\n\nWhat.\n\n## Alternatives\n\n- Other.\n\n"
    "## Consequences\n\n- Result.\n\n## Revisit when\n\n- Sign.\n"
)
INDEX = f"# Records\n\nIntro.\n\n## Format\n\nText.\n\n{adr.INDEX_START}\n\nOld list.\n"


def write_record(
    directory: Path,
    number: int,
    slug: str = "some-decision",
    title: str = "Some decision",
    status: str = "accepted",
    superseded_by: int | None = None,
    note: str = "Depends on: none",
    sections: str = SECTIONS,
) -> Path:
    """Write one record file and return its path."""
    path = directory / f"{number:04d}-{slug}.md"
    front_matter = "\n".join(
        [
            "---",
            f"number: {number}",
            f'title: "{title}"',
            f"status: {status}",
            "decided_on: 2026-12-19",
            f"superseded_by: {'null' if superseded_by is None else superseded_by}",
            "---",
        ]
    )
    note_block = f"{note}\n\n" if note else ""
    path.write_text(f"{front_matter}\n\n# ADR-{number:04d}: {title}\n\n{note_block}{sections}", encoding="utf-8")
    return path


def run_git(directory: Path, *args: str) -> None:
    """Run a git command in a test repository with a fixed author."""
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True, env=env)


class RecordTestCase(unittest.TestCase):
    """Gives each test an empty record folder with an index."""

    def setUp(self) -> None:
        """Create the folder and the index with its marker."""
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        (self.directory / "README.md").write_text(INDEX, encoding="utf-8")

    def tearDown(self) -> None:
        """Remove the folder."""
        self.temporary.cleanup()

    def run_command(self, *args: str, directory: Path | None = None) -> tuple[int, str]:
        """Run adr.py with the given arguments; return the exit code and what it wrote to standard error."""
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = adr.main(["--dir", str(directory or self.directory), *args])
        return code, errors.getvalue()

    def read_index(self) -> str:
        """Return the index text."""
        return (self.directory / "README.md").read_text(encoding="utf-8")


class IndexTests(RecordTestCase):
    """The list of records in the index."""

    def test_lists_every_record_in_number_order_and_keeps_the_rest_of_the_index(self) -> None:
        """The list holds one line per record, oldest first, and the text around it stays."""
        write_record(self.directory, 2, "second-choice", "Second choice", note="Depends on: ADR-0001")
        write_record(self.directory, 1, "first-choice", "First choice")
        self.assertEqual(self.run_command("index")[0], 0)
        text = self.read_index()
        self.assertIn(
            "- [ADR-0001](./0001-first-choice.md) First choice\n- [ADR-0002](./0002-second-choice.md) Second choice\n",
            text,
        )
        self.assertTrue(text.startswith("# Records\n\nIntro."))
        self.assertTrue(text.startswith(INDEX.removesuffix("Old list.\n")))
        self.assertNotIn("Old list.", text)

    def test_marks_superseded_and_retired_records(self) -> None:
        """Records that no longer apply are marked in the list."""
        write_record(
            self.directory,
            1,
            "old",
            "Old",
            status="superseded",
            superseded_by=3,
            note="2026-12-20: Replaced by ADR-0003. [Full version](https://example.org/old)",
            sections="",
        )
        write_record(
            self.directory,
            2,
            "gone",
            "Gone",
            status="retired",
            note="2026-12-20: Feature removed. [Full version](https://example.org/gone)",
            sections="",
        )
        write_record(self.directory, 3, "new", "New", note="Depends on: none\n\nSupersedes ADR-0001.")
        self.assertEqual(self.run_command("index")[0], 0)
        text = self.read_index()
        self.assertIn("Old — superseded by [ADR-0003](./0003-new.md)", text)
        self.assertIn("Gone — retired\n", text)

    def test_partial_replacement_can_link_to_a_later_record(self) -> None:
        write_record(self.directory, 1, note="Depends on: none\n\n2026-12-20: ADR-0002 replaces part of this choice.")
        write_record(self.directory, 2, note="Depends on: ADR-0001")
        self.assertEqual(self.run_command("index")[0], 0)
        self.assertEqual(self.run_command("check")[0], 0)

    def test_refuses_to_write_when_a_record_is_not_valid(self) -> None:
        """No list is written while a record has a problem."""
        write_record(self.directory, 2, status="invalid")
        self.assertEqual(self.run_command("index")[0], 1)
        self.assertEqual(self.read_index(), INDEX)

    def test_duplicate_marker_leaves_index_unchanged(self) -> None:
        original = INDEX + adr.INDEX_START + "\n"
        (self.directory / "README.md").write_text(original, encoding="utf-8")
        self.assertEqual(self.run_command("index")[0], 1)
        self.assertEqual(self.read_index(), original)

    def test_needs_the_marker_in_the_index(self) -> None:
        """An index without the marker is reported, not overwritten."""
        (self.directory / "README.md").write_text("# Records\n", encoding="utf-8")
        write_record(self.directory, 1)
        code, errors = self.run_command("index")
        self.assertEqual(code, 1)
        self.assertIn("expected exactly one index marker", errors)


class CheckTests(RecordTestCase):
    """The checks of single records and of the list."""

    def test_passes_when_the_list_is_current(self) -> None:
        """A valid folder with a current list passes."""
        write_record(self.directory, 1)
        self.run_command("index")
        self.assertEqual(self.run_command("check")[0], 0)

    def test_fails_when_the_list_is_out_of_date(self) -> None:
        """A record missing from the list is reported."""
        write_record(self.directory, 1)
        code, errors = self.run_command("check")
        self.assertEqual(code, 1)
        self.assertIn("out of date", errors)

    def test_reports_duplicate_numbers(self) -> None:
        """Numbers must be unique."""
        write_record(self.directory, 1, "first")
        write_record(self.directory, 1, "other-first")
        write_record(self.directory, 3, "third")
        errors = self.run_command("check")[1]
        self.assertIn("number 1 is also used by", errors)

    def test_allows_gaps_and_optional_dependencies(self) -> None:
        write_record(self.directory, 3, note="")
        self.assertEqual(self.run_command("index")[0], 0)
        self.assertEqual(self.run_command("check")[0], 0)

    def test_rejects_records_that_break_a_rule(self) -> None:
        """Each broken rule gives its own message."""
        cases = [
            ({"status": "proposed"}, "status must be one of"),
            ({"status": "retired", "superseded_by": 2}, "only valid for superseded"),
            ({"status": "retired", "sections": ""}, "needs a note"),
            ({"status": "maybe"}, "status must be one of"),
            ({"status": "superseded"}, "needs superseded_by"),
            ({"status": "superseded", "superseded_by": 9}, "superseded_by 0009 does not exist"),
            ({"status": "superseded", "superseded_by": 1}, "points to itself"),
            ({"superseded_by": 2}, "only valid for superseded"),
            ({"note": "Depends on: ADR-0099"}, "ADR-0099, which does not exist"),
            ({"note": "Depends on: ADR-0002"}, "may only build on older records"),
            ({"note": "Depends on: missing"}, "invalid or repeated"),
            ({"sections": SECTIONS.replace("## Revisit when\n\n- Sign.\n", "")}, "sections missing: Revisit when"),
            (
                {"sections": "## Decision\n\nWhat.\n\n" + SECTIONS.replace("## Decision\n\nWhat.\n\n", "")},
                "in the order",
            ),
            ({"sections": SECTIONS + "\n## Notes\n\nText.\n"}, "unknown sections: Notes"),
            ({"sections": SECTIONS + "\n## Sources\n\n"}, "empty sections must be left out: Sources"),
        ]
        for fields, message in cases:
            with self.subTest(message=message):
                write_record(self.directory, 1, "first-choice", "First choice", **fields)
                write_record(self.directory, 2, "second-choice", "Second choice")
                code, errors = self.run_command("check")
                self.assertEqual(code, 1)
                self.assertIn(message, errors)

    def test_rejects_a_bad_file_name_and_a_heading_that_does_not_match(self) -> None:
        """The file name and the heading must agree with the front matter."""
        write_record(self.directory, 1, "ok", "Ok")
        (self.directory / "2-bad_name.md").write_text("x", encoding="utf-8")
        path = write_record(self.directory, 2, "second", "Second")
        path.write_text(path.read_text().replace("# ADR-0002: Second", "# ADR-0002: Other"), encoding="utf-8")
        errors = self.run_command("check")[1]
        self.assertIn("2-bad_name.md: file name must be NNNN-short-slug.md", errors)
        self.assertIn("must be '# ADR-0002: Second'", errors)

    def test_accepts_the_records_in_this_repository(self) -> None:
        """The real docs/adr folder passes the checks without comparing with a base ref."""
        code, errors = self.run_command("check", "--base", "HEAD", directory=adr.DEFAULT_DIRECTORY)
        self.assertEqual(code, 0, errors)


class BaseRefTests(RecordTestCase):
    """The comparison of record numbers with the default branch."""

    def setUp(self) -> None:
        """Create a git repository with two records on main and a branch."""
        super().setUp()
        self.root = self.directory
        self.directory = self.root / "docs" / "adr"
        self.directory.mkdir(parents=True)
        (self.directory / "README.md").write_text(INDEX, encoding="utf-8")
        write_record(self.directory, 1, "first", "First")
        write_record(self.directory, 2, "main-second", "Main second")
        self.run_command("index")
        run_git(self.root, "init", "-q", "-b", "main")
        run_git(self.root, "add", "-A")
        run_git(self.root, "commit", "-q", "-m", "base")
        run_git(self.root, "checkout", "-q", "-b", "branch")

    def test_fails_when_a_number_is_used_by_another_record_on_main(self) -> None:
        """A branch that takes a number main already used is told to renumber."""
        run_git(self.root, "checkout", "-q", "main")
        write_record(self.directory, 3, "main-third", "Main third")
        self.run_command("index")
        run_git(self.root, "add", "-A")
        run_git(self.root, "commit", "-q", "-m", "main moves on")
        run_git(self.root, "checkout", "-q", "branch")
        write_record(self.directory, 3, "branch-third", "Branch third")
        self.run_command("index")
        code, errors = self.run_command("check", "--base", "main")
        self.assertEqual(code, 1)
        self.assertIn("number 3 is used on main by 0003-main-third.md", errors)

    def test_accepts_new_numbers(self) -> None:
        """A new record with a free number passes."""
        write_record(self.directory, 3, "branch-third", "Branch third")
        self.run_command("index")
        self.assertEqual(self.run_command("check", "--base", "main")[0], 0)

    def test_fails_for_a_base_that_does_not_exist(self) -> None:
        """A base ref given by name must exist."""
        code, errors = self.run_command("check", "--base", "nope")
        self.assertEqual(code, 1)
        self.assertIn("base ref nope not found", errors)

    def test_cannot_drop_last_published_record(self) -> None:
        (self.directory / "0002-main-second.md").unlink()
        self.assertEqual(self.run_command("index")[0], 0)
        code, errors = self.run_command("check", "--base", "main")
        self.assertEqual(code, 1)
        self.assertIn("published record missing", errors)


if __name__ == "__main__":
    unittest.main()
