#!/usr/bin/env python3
"""Keep the architecture decision records in docs/adr consistent.

    pipeline/adr/adr.py index                          rewrite the list of records in docs/adr/README.md
    pipeline/adr/adr.py check [--base REF]             check the records and the list; fail when a number
                                                       is already used by another record on REF

The format is described in docs/adr/README.md. Standard library only.
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[2] / "docs" / "adr"
INDEX_NAME = "README.md"
DEFAULT_BASE = "origin/main"
INDEX_START = "<!-- Start of the list written by pipeline/adr/adr.py index. Do not edit it by hand. -->"

STATUSES = ("accepted", "superseded", "retired")
SECTIONS = ("Context", "Decision", "Alternatives", "Consequences", "Revisit when", "Sources")
REQUIRED_SECTIONS = ("Context", "Decision", "Alternatives", "Consequences", "Revisit when")
FRONT_MATTER_KEYS = ("number", "title", "status", "decided_on", "superseded_by")

FILE_NAME = re.compile(r"^(\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
HEADING = re.compile(r"^# ADR-(\d{4}): (.*)$")
REFERENCE = re.compile(r"ADR-(\d{4})(?!\d)")
DEPENDS_ON = re.compile(r"^Depends on: (none|ADR-\d{4}(?:, ADR-\d{4})*)$", re.MULTILINE)


@dataclass(frozen=True)
class Record:
    """One decision record, as read from its file."""

    path: Path
    number: int
    title: str
    status: str
    decided_on: datetime.date
    superseded_by: int | None
    note: str
    sections: tuple[str, ...]


class RecordError(Exception):
    """One problem with a record, already worded for the reader."""


def split_front_matter(text: str) -> tuple[dict[str, str], list[str]]:
    """Return the front matter fields and the remaining lines of a record."""
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        raise RecordError("missing front matter")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise RecordError("front matter is not closed") from None
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        key, separator, value = line.partition(": ")
        if not separator or key in fields:
            raise RecordError(f"bad front matter line: {line!r}")
        fields[key] = value
    if tuple(fields) != FRONT_MATTER_KEYS:
        raise RecordError(f"front matter keys must be {', '.join(FRONT_MATTER_KEYS)} in this order")
    return fields, lines[end + 1 :]


def read_record(path: Path) -> Record:
    """Read one record file; raise RecordError on any problem with its structure."""
    name_match = FILE_NAME.match(path.name)
    if not name_match:
        raise RecordError("file name must be NNNN-short-slug.md (lowercase, dashed)")
    fields, body = split_front_matter(path.read_text(encoding="utf-8"))
    try:
        number = int(fields["number"])
        title = json.loads(fields["title"])
        decided_on = datetime.date.fromisoformat(fields["decided_on"])
        superseded_by = None if fields["superseded_by"] == "null" else int(fields["superseded_by"])
    except ValueError as error:
        raise RecordError(f"bad front matter value: {error}") from None
    if not isinstance(title, str) or not title:
        raise RecordError("title must be a quoted, non-empty text")
    if number != int(name_match.group(1)):
        raise RecordError(f"number {number} does not match the file name")
    if fields["status"] not in STATUSES:
        raise RecordError(f"status must be one of {', '.join(STATUSES)}")

    lines = "\n".join(body).strip("\n").split("\n")
    heading = HEADING.match(lines[0])
    if not heading or int(heading.group(1)) != number or heading.group(2) != title:
        raise RecordError(f"first line after the front matter must be '# ADR-{number:04d}: {title}'")
    note_lines: list[str] = []
    sections: list[str] = []
    for line in lines[1:]:
        section = re.match(r"^## (.*)$", line)
        if section:
            sections.append(section.group(1))
        elif not sections:
            note_lines.append(line)
    return Record(
        path, number, title, fields["status"], decided_on, superseded_by, "\n".join(note_lines).strip(), tuple(sections)
    )


def find_empty_sections(text: str) -> list[str]:
    """Return the names of '## ' sections that have no content."""
    parts = re.split(r"^## (.*)$", text, flags=re.MULTILINE)
    return [name for name, content in zip(parts[1::2], parts[2::2], strict=True) if not content.strip()]


def read_all_records(directory: Path) -> tuple[list[Record], list[str]]:
    """Read every record in the directory; return the records and the problems found."""
    records: list[Record] = []
    problems: list[str] = []
    for path in sorted(directory.glob("*.md")):
        if path.name == INDEX_NAME:
            continue
        try:
            record = read_record(path)
            empty = find_empty_sections(path.read_text(encoding="utf-8"))
            if empty:
                raise RecordError(f"empty sections must be left out: {', '.join(empty)}")
            records.append(record)
        except RecordError as error:
            problems.append(f"{path.name}: {error}")
    return records, problems


def find_referenced_numbers(text: str) -> set[int]:
    """Return the numbers of all ADR-NNNN references in a text."""
    return {int(match.group(1)) for match in REFERENCE.finditer(text)}


def check_records(records: list[Record]) -> list[str]:
    """Check the rules within and between records; return the problems found."""
    problems: list[str] = []
    by_number: dict[int, Record] = {}
    for record in records:
        if record.number in by_number:
            problems.append(
                f"{record.path.name}: number {record.number} is also used by {by_number[record.number].path.name}"
            )
        by_number.setdefault(record.number, record)
    for record in records:
        name = record.path.name
        known = [s for s in record.sections if s in SECTIONS]
        unknown = [s for s in record.sections if s not in SECTIONS]
        if unknown:
            problems.append(f"{name}: unknown sections: {', '.join(unknown)}")
        order = [SECTIONS.index(s) for s in known]
        if order != sorted(order) or len(set(record.sections)) != len(record.sections):
            problems.append(f"{name}: sections must be unique and in the order {', '.join(SECTIONS)}")
        if record.status == "accepted":
            absent = [s for s in REQUIRED_SECTIONS if s not in record.sections]
            if absent:
                problems.append(f"{name}: sections missing: {', '.join(absent)}")
        elif not DEPENDS_ON.sub("", record.note).strip():
            problems.append(f"{name}: needs a note explaining the change")
        dependencies = DEPENDS_ON.findall(record.note)
        if record.note.count("Depends on:") != len(dependencies) or len(dependencies) > 1:
            problems.append(f"{name}: invalid or repeated Depends on line")
        if record.status == "superseded" and record.superseded_by is None:
            problems.append(f"{name}: status superseded needs superseded_by")
        if record.superseded_by is not None:
            if record.status != "superseded":
                problems.append(f"{name}: superseded_by is only valid for superseded records")
            elif record.superseded_by == record.number:
                problems.append(f"{name}: superseded_by points to itself")
            elif record.superseded_by not in by_number:
                problems.append(f"{name}: superseded_by {record.superseded_by:04d} does not exist")
        # Update notes may point forward to a successor. Only dependencies must point back.
        older = find_referenced_numbers(" ".join(dependencies))
        for reference in sorted(find_referenced_numbers(record.note)):
            if reference not in by_number:
                problems.append(f"{name}: refers to ADR-{reference:04d}, which does not exist")
            elif reference >= record.number and reference in older:
                problems.append(f"{name}: may only build on older records, not on ADR-{reference:04d}")
    return problems


def render_list(records: list[Record]) -> str:
    """Return the list of records for the index, one line each, oldest first."""
    paths = {r.number: r.path.name for r in records}
    lines = []
    for record in sorted(records, key=lambda r: r.number):
        line = f"- [ADR-{record.number:04d}](./{record.path.name}) {record.title}"
        if record.superseded_by is not None:
            successor = record.superseded_by
            line += f" — superseded by [ADR-{successor:04d}](./{paths[successor]})"
        elif record.status == "retired":
            line += " — retired"
        lines.append(line)
    return "\n".join(lines)


def replace_list_in_index(index_text: str, records: list[Record]) -> str:
    """Keep the README through the marker and regenerate everything below it."""
    lines = index_text.splitlines()
    if lines.count(INDEX_START) != 1:
        raise RecordError(f"{INDEX_NAME}: expected exactly one index marker")
    prefix = "\n".join(lines[: lines.index(INDEX_START) + 1])
    return prefix + "\n\n" + render_list(records) + "\n"


def write_index(directory: Path) -> int:
    """Rewrite the list in the index after checking the records; return the exit code."""
    records, problems = read_all_records(directory)
    problems += check_records(records)
    index = directory / INDEX_NAME
    if not problems:
        try:
            index.write_text(replace_list_in_index(read_index(index), records), encoding="utf-8")
        except RecordError as error:
            problems.append(str(error))
    report(problems)
    return 1 if problems else 0


def read_index(index: Path) -> str:
    """Return the index text; raise RecordError when the file is missing."""
    if not index.is_file():
        raise RecordError(f"{INDEX_NAME}: missing")
    return index.read_text(encoding="utf-8")


def run_git(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a git command in the directory and return its result without raising."""
    return subprocess.run(["git", "-C", str(directory), *args], capture_output=True, text=True, check=False)


def find_numbers_taken_on_base(directory: Path, records: list[Record], base: str) -> list[str]:
    """Return a problem for each number used here by a different file than on the base ref."""
    listing = run_git(directory, "ls-tree", "--name-only", base, "--", ".")
    if listing.returncode != 0:
        return [f"cannot list {base}: {listing.stderr.strip()}"]
    current = {r.number: r.path.name for r in records}
    problems = []
    for path in listing.stdout.splitlines():
        name = Path(path).name
        match = FILE_NAME.fullmatch(name)
        if not match:
            continue
        number = int(match.group(1))
        if number not in current:
            problems.append(f"{name}: published record missing from this branch (base {base})")
        elif current[number] != name:
            problems.append(
                f"{current[number]}: number {number} is used on {base} by {name}. "
                "Keep the published record and change only the unmerged number."
            )
    return problems


def check_directory(directory: Path, base: str | None = None) -> int:
    """Check the records, the list in the index and the numbers on the base ref; return the exit code."""
    records, problems = read_all_records(directory)
    problems += check_records(records)
    ref = base or DEFAULT_BASE
    if run_git(directory, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0:
        problems += find_numbers_taken_on_base(directory, records, ref)
    elif base:
        problems.append(f"base ref {base} not found")
    else:
        sys.stderr.write(f"note: {ref} not found; numbers were not compared with it\n")
    if not problems:
        try:
            text = read_index(directory / INDEX_NAME)
            if text != replace_list_in_index(text, records):
                problems.append(f"{INDEX_NAME}: the list is out of date; run pipeline/adr/adr.py index")
        except RecordError as error:
            problems.append(str(error))
    report(problems)
    return 1 if problems else 0


def report(problems: list[str]) -> None:
    """Print each problem on its own line to standard error."""
    for problem in problems:
        sys.stderr.write(f"{problem}\n")


def main(argv: list[str] | None = None) -> int:
    """Read the command line and run the command; return the exit code."""
    parser = argparse.ArgumentParser(description="Keep the decision records in docs/adr consistent.")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIRECTORY, help="record folder (default: docs/adr)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("index", help="rewrite the list of records in the index")
    check = commands.add_parser("check", help="check the records and the list")
    check.add_argument(
        "--base", help=f"ref whose record numbers must stay unique (default: {DEFAULT_BASE} if it exists)"
    )
    args = parser.parse_args(argv)
    if args.command == "index":
        return write_index(args.dir)
    return check_directory(args.dir, args.base)


if __name__ == "__main__":
    sys.exit(main())
