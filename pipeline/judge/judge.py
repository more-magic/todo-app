#!/usr/bin/env python3
"""The judge decides how risky a pull request is, from the paths of the files it changes.

There are two risk classes:

- Low: every changed file is in a low-risk folder named in pipeline.toml, no file has an
  owner in CODEOWNERS, the change is not from a fork, and it changes no more lines than
  the limit in pipeline.toml.
- Highest: everything else. The comment lists the reasons.

In shadow mode the judge only records the class: it posts it as a comment on the pull
request, then sets the required `policy` status from pending to green, and the maintainer still
approves every change. On any error the status is not green, so the merge stays blocked.

It reads its rules from the default branch and the list of changed files from GitHub.
It never reads or runs the changed code.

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

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_VERSION = 1
MAX_FILES = 3000  # GitHub lists no more files than this for one pull request
MAX_PATHS_IN_COMMENT = 10


class JudgeError(Exception):
    """The judge cannot give a verdict."""


# --- The steps of one run, in order ---


def main():
    """Judge the pull request named in the environment; return the exit code."""
    github = GitHubClient(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    return judge_and_set_status(github, int(os.environ["PR_NUMBER"]), os.environ["HEAD_SHA"], os.environ["RUN_URL"])


def judge_and_set_status(github, number, sha, run_url):
    """Set `policy` to pending, judge the pull request, then set `policy`: green if judged, error otherwise.

    Pending comes first so that a rerun on a commit that is already green blocks the merge
    until the new verdict is in: if the final status cannot be sent, pending stays.
    """
    try:
        github.set_policy_status(sha, "pending", "The judge is working", run_url)
        verdict = judge_pull_request(github, number, sha, run_url)
    except Exception as error:  # whatever went wrong, the status must not be green
        print(f"error: {error!r}", file=sys.stderr)
        github.set_policy_status(sha, "error", "The judge could not give a verdict; see the run", run_url)
        return 1
    risk = risk_class_name(verdict)
    github.set_policy_status(sha, "success", f"Judged in shadow mode; risk class: {risk}", run_url)
    print(f"risk class: {risk}")
    return 0


def judge_pull_request(github, number, sha, run_url):
    """Classify the pull request at commit `sha`, post the verdict as a comment, and return it."""
    settings = parse_settings(read_repository_file("pipeline.toml"))
    owner_rules = parse_codeowners(read_repository_file(".github/CODEOWNERS"))

    pull = github.get_pull_request(number)
    check_pull_request_is_current(pull, sha)
    files = github.list_changed_files(number, pull["changed_files"])
    # The list belongs to this commit only if nothing was pushed while it was read.
    check_pull_request_is_current(github.get_pull_request(number), sha)

    verdict = classify_change(files, comes_from_fork(pull), settings, owner_rules)
    github.post_comment(number, build_comment_text(verdict, sha, run_url))
    return verdict


def read_repository_file(path):
    """Return the text of a file in the checkout the judge runs from."""
    return (REPOSITORY_ROOT / path).read_text(encoding="utf-8")


def check_pull_request_is_current(pull, sha):
    """Raise JudgeError unless the pull request is still at `sha` and goes to the default branch."""
    if pull["head"]["sha"] != sha:
        raise JudgeError("a newer commit exists; the run for that commit judges it")
    if pull["base"]["ref"] != pull["base"]["repo"]["default_branch"]:
        raise JudgeError("the pull request does not go to the default branch")


def comes_from_fork(pull):
    """Return True if the pull request's branch is in another repository."""
    head_repo = pull["head"]["repo"]  # empty when the fork was deleted
    return head_repo is None or head_repo["id"] != pull["base"]["repo"]["id"]


# --- The settings in pipeline.toml ---


@dataclass(frozen=True)
class Settings:
    """The judge's settings from pipeline.toml."""

    low_risk_folders: tuple[str, ...]
    max_changed_lines: int


def parse_settings(text):
    """Return the Settings in the text of pipeline.toml; raise JudgeError if anything is unexpected."""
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


# --- The owners in CODEOWNERS ---

NAME = r"[\w.-]+"
OWNER = re.compile(r"@[\w-]+(/[\w.-]+)?")


def parse_codeowners(text):
    """Return the lines of CODEOWNERS as (regular expression, owners) pairs, in file order."""
    rules = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pattern, *owners = line.split()
        if not all(OWNER.fullmatch(owner) for owner in owners):
            raise JudgeError(f"CODEOWNERS: owners not understood: {line}")
        rules.append((codeowners_pattern_to_regex(pattern), tuple(owners)))
    return rules


def codeowners_pattern_to_regex(pattern):
    """Return a regular expression for one CODEOWNERS pattern; raise JudgeError for unknown forms.

    Only the forms this project uses are understood: /folder/, /file, name, name/ and
    /folder/**/name/. Anything else is an error, so that the judge never guesses.
    """
    if re.fullmatch(rf"/({NAME}/)*{NAME}/?", pattern):  # /folder/ or /file
        start, rest = "", pattern[1:]
    elif re.fullmatch(rf"{NAME}/?", pattern):  # name or name/, at any depth
        start, rest = "(.*/)?", pattern
    elif re.fullmatch(rf"/({NAME}/)+\*\*/({NAME}/)+", pattern):  # /folder/**/name/
        start, rest = "", pattern[1:]
    else:
        raise JudgeError(f"CODEOWNERS: pattern not understood: {pattern}")
    body = re.escape(rest).replace(r"/\*\*/", "/(.*/)?")
    end = ".+" if rest.endswith("/") else "(/.+)?"
    return re.compile(start + body + end, re.DOTALL)


def find_owners(path, owner_rules):
    """Return the owners of a path; the last matching line wins, as on GitHub."""
    for regex, owners in reversed(owner_rules):
        if regex.fullmatch(path):
            return owners
    return ()


# --- The verdict ---


@dataclass(frozen=True)
class Verdict:
    """The risk class of a change, and the reasons for it."""

    low_risk: bool
    reasons: tuple[tuple[str, tuple[str, ...]], ...]  # (reason, paths)


def classify_change(files, from_fork, settings, owner_rules):
    """Return the Verdict for a change: low risk only if nothing makes it the highest class."""
    paths = sorted({f[key] for f in files for key in ("filename", "previous_filename") if f.get(key)})
    if not paths:
        raise JudgeError("the pull request changes no files")
    changed_lines = sum(f["additions"] + f["deletions"] for f in files)

    owned = tuple(p for p in paths if find_owners(p, owner_rules))
    outside = tuple(p for p in paths if p not in owned and not p.startswith(settings.low_risk_folders))
    reasons = []
    if from_fork:
        reasons.append(("The change comes from a fork", ()))
    if owned:
        reasons.append(("Files with an owner", owned))
    if outside:
        reasons.append(("Files outside the low-risk folders", outside))
    if changed_lines > settings.max_changed_lines:
        reasons.append((f"{changed_lines} changed lines; the limit is {settings.max_changed_lines}", ()))
    if reasons:
        return Verdict(False, tuple(reasons))
    return Verdict(True, (("All files are in low-risk folders, and the change is small", ()),))


def risk_class_name(verdict):
    """Return the name of the verdict's risk class: "low" or "highest"."""
    return "low" if verdict.low_risk else "highest"


def build_comment_text(verdict, sha, run_url):
    """Return the Markdown text of the verdict comment."""
    risk = risk_class_name(verdict)
    would = "no approval by the maintainer" if verdict.low_risk else "approval by the maintainer"
    lines = [f"**Risk class: {risk}.** Commit {sha}.", "", f"The judge would have asked for {would}.", ""]
    for reason, paths in verdict.reasons:
        lines.append(f"- {reason}" + (":" if paths else "."))
        lines += [f"  - {format_path_as_code(path)}" for path in paths[:MAX_PATHS_IN_COMMENT]]
        if len(paths) > MAX_PATHS_IN_COMMENT:
            lines.append(f"  - and {len(paths) - MAX_PATHS_IN_COMMENT} more")
    record = json.dumps({"commit": sha, "class": risk})
    lines += [
        "",
        f"Shadow mode: this is only a record, and nothing is decided by it. [Run]({run_url})",
        f"<!-- judge {record} -->",
    ]
    return "\n".join(lines)


def format_path_as_code(path):
    """Return a file name as safe Markdown code; file names come from the change and are not trusted."""
    return "`" + "".join(c if c.isprintable() and c != "`" else "?" for c in path) + "`"


# --- GitHub ---


class GitHubClient:
    """The few calls to GitHub's REST API that the judge needs, for one repository."""

    def __init__(self, repository, token):
        """Remember the repository ("owner/name") and the judge app's token."""
        self.repository = repository
        self.token = token

    def get_pull_request(self, number):
        """Return the pull request as GitHub describes it."""
        return self._request("GET", f"pulls/{number}")

    def list_changed_files(self, number, expected_count):
        """Return all changed files of the pull request; raise JudgeError if any are missing."""
        if expected_count > MAX_FILES:
            raise JudgeError(f"more than {MAX_FILES} files; GitHub does not list them all")
        files = []
        for page in range(1, expected_count // 100 + 2):
            files += self._request("GET", f"pulls/{number}/files?per_page=100&page={page}")
        if len(files) != expected_count:
            raise JudgeError(f"GitHub listed {len(files)} of {expected_count} files")
        return files

    def post_comment(self, number, text):
        """Post a comment on the pull request."""
        self._request("POST", f"issues/{number}/comments", {"body": text})

    def set_policy_status(self, sha, state, description, run_url):
        """Set the `policy` status on a commit."""
        self._request(
            "POST",
            f"statuses/{sha}",
            {
                "context": "policy",
                "state": state,
                "description": description[:140],
                "target_url": run_url,
            },
        )

    def _request(self, method, path, data=None):
        """Send one request for this repository and return the answer as JSON."""
        request = urllib.request.Request(
            f"https://api.github.com/repos/{self.repository}/{path}",
            method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - always https
            return json.load(response)


if __name__ == "__main__":
    sys.exit(main())
