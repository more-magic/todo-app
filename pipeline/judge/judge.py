#!/usr/bin/env python3
"""The judge, in shadow mode: it records what it would decide about a pull request.

It reads the list of changed files through GitHub and its rules from the checkout it
runs in, which must be the default branch. It never reads or runs the changed code.

A green `policy` status means "the judge has judged this commit", not "this is safe".
On any error the status is not green, so the merge stays blocked.

Environment: GITHUB_TOKEN (the judge app), GITHUB_REPOSITORY, PR_NUMBER, HEAD_SHA, RUN_URL.
"""

import json
import os
import re
import sys
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_VERSION = 1
MAX_FILES = 3000  # GitHub lists no more files than this for one pull request
SHOWN_PATHS = 10


class JudgeError(Exception):
    """The judge cannot give a verdict."""


# --- Rules from the default branch ---


@dataclass(frozen=True)
class Settings:
    low_risk_folders: tuple[str, ...]
    max_changed_lines: int


def read_settings(text):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise JudgeError(f"pipeline.toml: {error}") from error
    if data.get("version") != SETTINGS_VERSION:
        raise JudgeError(f"pipeline.toml: version must be {SETTINGS_VERSION}")
    risk = data.get("risk")
    if not isinstance(risk, dict) or set(risk) != {"low_risk_folders", "max_changed_lines"}:
        raise JudgeError("pipeline.toml: [risk] needs exactly low_risk_folders and max_changed_lines")
    folders, limit = risk["low_risk_folders"], risk["max_changed_lines"]
    if not isinstance(folders, list) or not all(
        isinstance(folder, str) and re.fullmatch(r"([\w-][\w.-]*/)+", folder) for folder in folders
    ):
        raise JudgeError('pipeline.toml: low_risk_folders must be folders such as "docs/reference/"')
    if type(limit) is not int or limit < 0:
        raise JudgeError("pipeline.toml: max_changed_lines must be a whole number")
    return Settings(tuple(folders), limit)


NAME = r"[\w.-]+"
OWNER = re.compile(r"@[\w-]+(/[\w.-]+)?")


def owner_pattern(pattern):
    """Turn one CODEOWNERS pattern into a regular expression.

    Only the forms this project uses are understood: /folder/, /file, name, name/ and
    /folder/**/name/. Anything else is an error, so that the judge never guesses.
    """
    if re.fullmatch(rf"/({NAME}/)*{NAME}/?", pattern):
        start, rest = "", pattern[1:]
    elif re.fullmatch(rf"{NAME}/?", pattern):
        start, rest = "(.*/)?", pattern
    elif re.fullmatch(rf"/({NAME}/)+\*\*/({NAME}/)+", pattern):
        start, rest = "", pattern[1:]
    else:
        raise JudgeError(f"CODEOWNERS: pattern not understood: {pattern}")
    body = re.escape(rest).replace(r"/\*\*/", "/(.*/)?")
    end = ".+" if rest.endswith("/") else "(/.+)?"
    return re.compile(start + body + end, re.DOTALL)


def read_codeowners(text):
    rules = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pattern, *owners = line.split()
        if not all(OWNER.fullmatch(owner) for owner in owners):
            raise JudgeError(f"CODEOWNERS: owners not understood: {line}")
        rules.append((owner_pattern(pattern), tuple(owners)))
    return rules


def owners_of(path, rules):
    """The last matching line wins, as on GitHub."""
    for regex, owners in reversed(rules):
        if regex.fullmatch(path):
            return owners
    return ()


# --- The verdict ---


@dataclass(frozen=True)
class Verdict:
    low_risk: bool
    reasons: tuple[tuple[str, tuple[str, ...]], ...]  # (reason, paths)


def judge(files, from_fork, settings, rules):
    """Classify a change by its files. Anything that is not clearly low risk is highest."""
    paths = sorted({f[key] for f in files for key in ("filename", "previous_filename") if f.get(key)})
    if not paths:
        raise JudgeError("the pull request changes no files")
    lines = sum(f["additions"] + f["deletions"] for f in files)

    owned = tuple(p for p in paths if owners_of(p, rules))
    outside = tuple(
        p for p in paths if p not in owned and not p.startswith(settings.low_risk_folders)
    )
    reasons = []
    if from_fork:
        reasons.append(("The change comes from a fork", ()))
    if owned:
        reasons.append(("Files with an owner", owned))
    if outside:
        reasons.append(("Files outside the low-risk folders", outside))
    if lines > settings.max_changed_lines:
        reasons.append((f"{lines} changed lines; the limit is {settings.max_changed_lines}", ()))
    if reasons:
        return Verdict(False, tuple(reasons))
    return Verdict(True, (("All files are in low-risk folders, and the change is small", ()),))


def code(path):
    """Show a path as code. File names come from the change, so they are not trusted."""
    return "`" + "".join(c if c.isprintable() and c != "`" else "?" for c in path) + "`"


def comment(verdict, sha, run_url):
    name = "low" if verdict.low_risk else "highest"
    would = "no approval by the maintainer" if verdict.low_risk else "approval by the maintainer"
    lines = [f"**Risk class: {name}.** Commit {sha}.", "", f"The judge would have asked for {would}.", ""]
    for reason, paths in verdict.reasons:
        lines.append(f"- {reason}" + (":" if paths else "."))
        lines += [f"  - {code(path)}" for path in paths[:SHOWN_PATHS]]
        if len(paths) > SHOWN_PATHS:
            lines.append(f"  - and {len(paths) - SHOWN_PATHS} more")
    record = json.dumps({"commit": sha, "class": name})
    lines += [
        "",
        f"Shadow mode: this is only a record, and nothing is decided by it. [Run]({run_url})",
        f"<!-- judge {record} -->",
    ]
    return "\n".join(lines)


# --- GitHub ---


def github(method, path, data=None):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        method=method,
        data=None if data is None else json.dumps(data).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def read_files(number, expected):
    if expected > MAX_FILES:
        raise JudgeError(f"more than {MAX_FILES} files; GitHub does not list them all")
    files = []
    for page in range(1, expected // 100 + 2):
        files += github("GET", f"pulls/{number}/files?per_page=100&page={page}")
    if len(files) != expected:
        raise JudgeError(f"GitHub listed {len(files)} of {expected} files")
    return files


def run(number, sha, run_url):
    settings = read_settings((ROOT / "pipeline.toml").read_text(encoding="utf-8"))
    rules = read_codeowners((ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))

    def current():
        pull = github("GET", f"pulls/{number}")
        if pull["head"]["sha"] != sha:
            raise JudgeError("a newer commit exists; the run for that commit judges it")
        if pull["base"]["ref"] != pull["base"]["repo"]["default_branch"]:
            raise JudgeError("the pull request does not go to the default branch")
        return pull

    pull = current()
    files = read_files(number, pull["changed_files"])
    current()  # the list belongs to this commit only if nothing was pushed in between
    head_repo = pull["head"]["repo"]  # empty when the fork was deleted
    from_fork = head_repo is None or head_repo["id"] != pull["base"]["repo"]["id"]
    verdict = judge(files, from_fork, settings, rules)
    github("POST", f"issues/{number}/comments", {"body": comment(verdict, sha, run_url)})
    return verdict


def set_status(sha, state, description, run_url):
    github("POST", f"statuses/{sha}", {
        "context": "policy", "state": state, "description": description[:140], "target_url": run_url,
    })


def main():
    sha, run_url = os.environ["HEAD_SHA"], os.environ["RUN_URL"]
    try:
        verdict = run(int(os.environ["PR_NUMBER"]), sha, run_url)
    except Exception as error:  # whatever went wrong, the status must not stay green
        print(f"error: {error!r}", file=sys.stderr)
        set_status(sha, "error", "The judge could not give a verdict; see the run", run_url)
        return 1
    name = "low" if verdict.low_risk else "highest"
    set_status(sha, "success", f"Judged in shadow mode; risk class: {name}", run_url)
    print(f"risk class: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
