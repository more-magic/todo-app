#!/usr/bin/env python3
"""Keep the architecture decision records in docs/adr consistent.

    pipeline/adr/adr.py index                          rewrite the list of records in docs/adr/README.md
    pipeline/adr/adr.py check [--base REF]             check the records and the list; fail when a number
                                                       is already used by another record on REF
    pipeline/adr/adr.py renumber FILE NEW [--refs P…]  give a record a new number, then rewrite the list

The format is described in docs/adr/README.md. Standard library only.
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[2] / "docs" / "adr"
INDEX_NAME = "README.md"
DEFAULT_BASE = "origin/main"
INDEX_START = "<!-- Start of the list written by pipeline/adr/adr.py index. Do not edit it by hand. -->"
INDEX_END = "<!-- End of the list. -->"

STATUSES = ("proposed", "accepted", "superseded", "retired")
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
    return Record(path, number, title, fields["status"], decided_on, superseded_by,
                  "\n".join(note_lines).strip(), tuple(sections))


def find_empty_sections(text: str) -> list[str]:
    """Return the names of '## ' sections that have no content."""
    parts = re.split(r"^## (.*)$", text, flags=re.MULTILINE)
    return [name for name, content in zip(parts[1::2], parts[2::2]) if not content.strip()]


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
            problems.append(f"{record.path.name}: number {record.number} is also used by "
                            f"{by_number[record.number].path.name}")
        by_number.setdefault(record.number, record)
    if by_number:
        missing = sorted(set(range(1, max(by_number) + 1)) - set(by_number))
        if missing:
            problems.append(f"numbers missing: {', '.join(f'{n:04d}' for n in missing)}")
    for record in records:
        name = record.path.name
        known = [s for s in record.sections if s in SECTIONS]
        unknown = [s for s in record.sections if s not in SECTIONS]
        if unknown:
            problems.append(f"{name}: unknown sections: {', '.join(unknown)}")
        order = [SECTIONS.index(s) for s in known]
        if order != sorted(order) or len(set(record.sections)) != len(record.sections):
            problems.append(f"{name}: sections must be unique and in the order {', '.join(SECTIONS)}")
        if record.status != "retired":
            absent = [s for s in REQUIRED_SECTIONS if s not in record.sections]
            if absent:
                problems.append(f"{name}: sections missing: {', '.join(absent)}")
            if not DEPENDS_ON.search(record.note):
                problems.append(f"{name}: needs a line 'Depends on: none' or 'Depends on: ADR-NNNN, ...'")
        if record.status == "superseded" and record.superseded_by is None:
            problems.append(f"{name}: status superseded needs superseded_by")
        if record.superseded_by is not None:
            if record.status not in ("superseded", "retired"):
                problems.append(f"{name}: superseded_by is only valid for superseded or retired records")
            elif record.superseded_by == record.number:
                problems.append(f"{name}: superseded_by points to itself")
            elif record.superseded_by not in by_number:
                problems.append(f"{name}: superseded_by {record.superseded_by:04d} does not exist")
        for reference in sorted(find_referenced_numbers(record.note)):
            if reference not in by_number:
                problems.append(f"{name}: refers to ADR-{reference:04d}, which does not exist")
            elif reference >= record.number and record.status != "retired":
                problems.append(f"{name}: may only build on older records, not on ADR-{reference:04d}")
    return problems


def render_list(records: list[Record]) -> str:
    """Return the list of records for the index, one line each, oldest first."""
    lines = []
    for record in sorted(records, key=lambda r: r.number):
        line = f"- [ADR-{record.number:04d}](./{record.path.name}) {record.title}"
        if record.superseded_by is not None:
            line += f" — {'retired, ' if record.status == 'retired' else ''}superseded by ADR-{record.superseded_by:04d}"
        elif record.status == "retired":
            line += " — retired"
        lines.append(line)
    return "\n".join(lines)


def replace_list_in_index(index_text: str, records: list[Record]) -> str:
    """Return the index text with the part between the two markers replaced by the current list."""
    start, end = index_text.find(INDEX_START), index_text.find(INDEX_END)
    if start < 0 or end < start:
        raise RecordError(f"{INDEX_NAME}: needs the two marker lines around the list")
    return index_text[: start + len(INDEX_START)] + "\n\n" + render_list(records) + "\n\n" + index_text[end:]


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
    on_base = {int(m.group(1)): m.group(0) for m in map(FILE_NAME.match, (Path(n).name for n in listing.stdout.split())) if m}
    return [f"{r.path.name}: number {r.number} is used on {base} by {on_base[r.number]}; "
            "run pipeline/adr/adr.py renumber"
            for r in records if r.number in on_base and on_base[r.number] != r.path.name]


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


def replace_references(text: str, old: int, new: int) -> str:
    """Return the text with every ADR-old reference changed to ADR-new."""
    return re.sub(rf"ADR-{old:04d}(?!\d)", f"ADR-{new:04d}", text)


def list_markdown_files(paths: list[Path]) -> list[Path]:
    """Return the given files, and the Markdown files inside the given folders."""
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.rglob("*.md")) if path.is_dir() else [path])
    return files


def renumber_record(directory: Path, file: str, new: int, reference_paths: list[Path]) -> int:
    """Give one record a new number, update references to it, and rewrite the list; return the exit code."""
    source = directory / file
    if not source.is_file() or not FILE_NAME.match(source.name):
        report([f"{file}: not a record in {directory}"])
        return 1
    records, problems = read_all_records(directory)
    if problems:
        report(problems)
        return 1
    old = read_record(source).number
    if new < 1 or any(r.number == new for r in records):
        report([f"number {new} is not free"])
        return 1
    target = directory / f"{new:04d}-{FILE_NAME.match(source.name).group(2)}.md"
    after = [replace(r, number=new, path=target) if r.path == source else r for r in records]
    after_problems = [p for p in check_records(after) if "may only build on older" not in p]
    if after_problems:
        report(["nothing changed; the result would not be valid:", *after_problems])
        return 1
    text = source.read_text(encoding="utf-8")
    text = re.sub(r"^number: \d+$", f"number: {new}", text, count=1, flags=re.MULTILINE)
    text = re.sub(r"^# ADR-\d{4}:", f"# ADR-{new:04d}:", text, count=1, flags=re.MULTILINE)
    source.unlink()
    target.write_text(replace_references(text, old, new), encoding="utf-8")
    for path in list_markdown_files(reference_paths):
        if path != target:
            original = path.read_text(encoding="utf-8")
            changed = replace_references(original, old, new)
            if changed != original:
                path.write_text(changed, encoding="utf-8")
    sys.stdout.write(f"{source.name} -> {target.name}\n")
    return write_index(directory)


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
    check.add_argument("--base", help=f"ref whose record numbers must stay unique (default: {DEFAULT_BASE} if it exists)")
    renumber = commands.add_parser("renumber", help="give a record a new number")
    renumber.add_argument("file", help="file name of the record, such as 0006-some-decision.md")
    renumber.add_argument("new", type=int, help="the new, unused number")
    renumber.add_argument("--refs", nargs="*", type=Path, default=[],
                          help="files or folders whose ADR-OLD references change too")
    args = parser.parse_args(argv)
    if args.command == "index":
        return write_index(args.dir)
    if args.command == "check":
        return check_directory(args.dir, args.base)
    return renumber_record(args.dir, args.file, args.new, args.refs)


if __name__ == "__main__":
    sys.exit(main())
