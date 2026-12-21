"""Rehearse the supervised launcher, one event and at most one role per invocation."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import tomllib

from github import GitHub
from harness import run_harness

HERE = Path(__file__).resolve().parent
HEADINGS = ("Goal", "Out of scope", 'What "done" means', "Confirmed examples")
# The Bug form has one optional field after the required answers.
FORM_HEADING = re.compile(r"^### (" + "|".join(map(re.escape, (*HEADINGS, "Caused by"))) + r")$", re.MULTILINE)


@dataclass(frozen=True)
class Stage:
    """Describe the board transition and the role that owns its output."""

    ready: str
    active: str
    role: str

    def branch(self, number):
        """Use one branch per issue and stage across all attempts."""
        return f"agent/demo-{number}-{self.role}"


CONTRACT = Stage("Ready for contract", "Contract", "contract_author")
PLAN = Stage("Ready for coding", "Coding", "planner")


def issue_number(event_name, event, settings):
    """Accept a maintainer wake-up or the merge of a writer contract into main."""
    if event_name == "pull_request":
        pull = event["pull_request"]
        if not (pull["merged"] and pull["base"]["ref"] == "main" and
                (pull["head"]["repo"] or {}).get("id") == pull["base"]["repo"]["id"] and
                pull["user"]["login"] == settings["writer"]):
            return None
        match = re.fullmatch(r"agent/demo-([1-9][0-9]*)-contract_author", pull["head"]["ref"])
        return int(match[1]) if match else None
    if event["sender"]["login"] != settings["maintainer"]:
        return None
    if event_name == "workflow_dispatch":
        number = int(event["inputs"]["issue"])
        return number if number > 0 else None
    if event_name == "issues":
        if event["action"] == "labeled" and event["label"]["name"] == settings["label"]:
            return event["issue"]["number"]
        if event["action"] == "status_changed" and event["status"]["name"] in (CONTRACT.ready, PLAN.ready):
            return event["issue"]["number"]
    return None


def freeze_intent(issue):
    """Require each section shared by the Change and Bug forms exactly once."""
    body = (issue["body"] or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = FORM_HEADING.split(body)
    for heading in HEADINGS:
        answers = [text.strip() for title, text in zip(parts[1::2], parts[2::2]) if title == heading]
        if len(answers) != 1 or answers[0] in ("", "_No response_"):
            raise ValueError(f"Missing or ambiguous issue section: {heading}")
    return f"# {issue['title']}\n\n{body}\n"


def simulate(stage, intent, timeout):
    """Run only the trusted fixture in a fresh directory, never a command from the issue."""
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder)
        role = HERE.parent / "roles" / f"{stage.role}.md"
        (workspace / "role.md").write_bytes(role.read_bytes())
        (workspace / "intent.md").write_text(intent)
        command = [sys.executable, "-I", str(HERE / "simulate.py"), stage.role]
        outcome = run_harness(command, workspace, timeout)
        if outcome != "success":
            return outcome, None
        try:
            output = (workspace / "result.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return "error", None
        return ("success", output) if output.strip() else ("error", None)


def next_attempt(github, branch, folder, role, settings):
    """Read only this role's failures so merged contracts cannot consume planner retries."""
    for attempt in range(1, settings["retries"] + 2):
        path = f"{folder}/{role}-failure-{attempt}.json"
        failure = github.read_file(branch, path)
        if failure is None:
            return path, attempt
        if attempt > settings["retries"]:
            raise RuntimeError("Retries exhausted. Maintainer intervention required.")
        if time.time() < json.loads(failure)["retry_after"]:
            return None


def rehearse(github, issue, column, stage, config):
    """Resume from the frozen intent or published output after an interrupted run."""
    settings = config["launcher"]
    number = issue["number"]
    branch = stage.branch(number)
    folder = f"changes/{number}"
    intent_path = f"{folder}/intent.md"
    result_path = f"{folder}/{stage.role}-demo.md"
    if config["roles"][stage.role]["model"] != "simulation":
        raise RuntimeError("Real agents require the sandbox")
    if github.find_pull(branch):
        return "Pull request already exists"
    # Validate before claiming a new card. Retries always use the snapshot if one exists.
    intent = github.read_file(branch, intent_path)
    if intent is None:
        intent = github.read_file("main", intent_path)
    if intent is None:
        try:
            intent = freeze_intent(issue)
        except ValueError:
            github.move_card(number, column, "Backlog")
            raise
    if column == stage.ready:
        github.move_card(number, column, stage.active)
    github.start_branch(branch)
    saved = github.read_file(branch, intent_path)
    if saved is None:
        github.create_file(branch, intent_path, intent, f"Freeze intent for #{number}")
    elif saved != intent:
        raise RuntimeError("Frozen intent changed during pickup")
    if github.read_file(branch, result_path) is None:
        attempt = next_attempt(github, branch, folder, stage.role, settings)
        if not attempt:
            return "Retry delay has not elapsed"
        failure_path, count = attempt
        outcome, output = simulate(stage, intent, settings["timeout_seconds"])
        if outcome != "success":
            failure = {"outcome": outcome, "retry_after": int(time.time()) + settings["retry_delay_seconds"]}
            github.create_file(branch, failure_path, json.dumps(failure), f"Record {outcome} for #{number}")
            if count > settings["retries"]:
                raise RuntimeError(f"Harness {outcome}. Retries exhausted. Maintainer intervention required.")
            raise RuntimeError(f"Harness {outcome}. Check the attempt record before dispatching again.")
        github.create_file(branch, result_path, output, f"Rehearse {stage.role} for #{number}")
    pull = github.open_draft(number, branch, stage.role)
    return f"Opened draft #{pull['number']}"


def launch(github, event_name, event, config):
    """Revalidate live work after queueing and advance only an eligible rehearsal."""
    settings = config["launcher"]
    number = issue_number(event_name, event, settings)
    if not number:
        return "Unrelated event"
    issue = github.repo(f"issues/{number}")
    if ("pull_request" in issue or issue["state"] != "open" or
            issue["user"]["login"] != settings["maintainer"] or
            settings["label"] not in {label["name"] for label in issue["labels"]}):
        return "Issue is not eligible"
    column = github.read_card(number)[0]
    if event_name == "issues" and event["action"] == "status_changed" and event["status"]["name"] != column:
        return "Stale status event"
    if event_name == "pull_request":
        if column != CONTRACT.active:
            return "Contract already handled or withdrawn"
        pull = github.find_pull(CONTRACT.branch(number))
        if not pull or pull["number"] != event["number"] or not pull["merged_at"]:
            raise RuntimeError("Cannot verify the merged contract pull request")
        if not github.read_file("main", f"changes/{number}/intent.md"):
            raise RuntimeError("Missing merged intent")
        github.move_card(number, column, PLAN.ready)
        column = PLAN.ready
    for stage in (CONTRACT, PLAN):
        if column == stage.ready or (column == stage.active and event_name == "workflow_dispatch"):
            return rehearse(github, issue, column, stage, config)
    return "No eligible stage"


def main():
    """Read the trusted checkout's settings and GitHub's event file."""
    config = tomllib.loads((HERE.parents[1] / "pipeline.toml").read_text())
    github = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], config["launcher"]["project"])
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    print(launch(github, os.environ["GITHUB_EVENT_NAME"], event, config))


if __name__ == "__main__":
    main()
