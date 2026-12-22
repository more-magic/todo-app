"""Launch one supervised agent role on a GitHub Actions runner.

The workflow checks out the pipeline and passes a scenario. The launcher checks
the live issue and board, prepares the role's workspace and publishes a draft PR.
Rehearsals use a simulator. Only a manual contract request starts Claude Code
inside Docker Sandbox. The writer credentials stay on the runner.
"""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import tomllib

from contract import create_draft_contract_pull_request
from github import GitHub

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

    def branch_name(self, number):
        """Use one branch per issue and stage across all attempts."""
        return f"agent/demo-{number}-{self.role}"


CONTRACT = Stage("Ready for contract", "Contract", "contract_author")
PLAN = Stage("Ready for coding", "Coding", "planner")


def main():
    """Connect the selected scenario to the runner's trusted settings and writer identity."""
    args = parse_arguments(sys.argv[1:])
    config = tomllib.loads((HERE.parents[1] / "pipeline.toml").read_text())
    github = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], config["launcher"]["project"])
    print(run_scenario(github, config, args, os.environ["GITHUB_ACTOR"]))


def parse_arguments(arguments):
    """Parse the scenario and its issue or pull request number."""
    parser = argparse.ArgumentParser(description=__doc__)
    scenarios = parser.add_subparsers(dest="scenario", required=True)
    start = scenarios.add_parser("start", help="Pick up a ready issue")
    start.add_argument("--issue", required=True, type=int)
    start.add_argument("--expected-column", default="", help="Column from a status change")
    merged = scenarios.add_parser("contract-merged", help="Advance a merged contract to planning")
    merged.add_argument("--pr", required=True, type=int)
    resume = scenarios.add_parser("resume", help="Manually start or resume an issue")
    resume.add_argument("--issue", required=True, type=int)
    live = scenarios.add_parser("run", help="Run a configured live role on a rehearsed issue")
    live.add_argument("--role", required=True)
    live.add_argument("--issue", required=True, type=int)
    args = parser.parse_args(arguments)
    number = args.pr if args.scenario == "contract-merged" else args.issue
    if number < 1:
        parser.error("Expected a positive issue or pull request number")
    return args


def run_scenario(github, config, args, actor):
    """Handle a verified merge or a maintainer request to start or resume work."""
    if args.scenario == "contract-merged":
        return advance_merged_contract(github, config, args.pr)
    if actor != config["launcher"]["maintainer"]:
        return "Only the maintainer can start or resume work"
    if args.scenario == "run":
        return run_live_role(github, config, args.issue, args.role)
    if args.scenario == "start":
        return run_issue_stage(github, config, args.issue, expected_column=args.expected_column)
    return run_issue_stage(github, config, args.issue, allow_resume=True)


def validate_live_role(config, role):
    """Reject unknown, disabled or unsupported roles before reading any role files."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", role) or role not in config["roles"]:
        raise ValueError("Unknown role. Choose a role defined in pipeline.toml.")
    settings = config["roles"][role]
    if settings.get("live") is not True:
        raise ValueError(f"Role {role} is disabled for live runs")
    if role != CONTRACT.role:
        raise ValueError(f"No live handler for role {role}")
    model = settings.get("model")
    timeout = settings.get("timeout_seconds")
    if not isinstance(model, str) or not model.strip() or model == "simulation":
        raise ValueError(f"Expected a live model for role {role}")
    if type(timeout) is not int or timeout <= 0:
        raise ValueError(f"Expected a positive timeout_seconds for role {role}")
    return settings


def run_live_role(github, config, number, role):
    """Verify the role's stage and frozen intent before starting the contract author."""
    settings = validate_live_role(config, role)
    issue = read_eligible_issue(github, number, config["launcher"])
    if not issue or github.read_card(number)[0] != CONTRACT.active:
        raise RuntimeError("Expected a labeled maintainer issue in Contract")
    intent = format_validated_intent(issue)
    snapshot = github.read_file(CONTRACT.branch_name(number), f"changes/{number}/intent.md")
    if snapshot is None:
        raise RuntimeError("Run the contract rehearsal first to freeze the issue")
    if snapshot != intent:
        raise RuntimeError("Issue changed since rehearsal. Review the frozen intent.")
    return create_draft_contract_pull_request(github, number, intent, settings)


def read_eligible_issue(github, number, settings):
    """Return the open, labeled issue only if the maintainer authored it."""
    issue = github.repo(f"issues/{number}")
    if "pull_request" in issue or issue["state"] != "open":
        return None
    if issue["user"]["login"] != settings["maintainer"]:
        return None
    if settings["label"] not in {label["name"] for label in issue["labels"]}:
        return None
    return issue


def run_issue_stage(github, config, number, *, expected_column="", allow_resume=False):
    """Select the role from the live card and allow only manual recovery of active work."""
    issue = read_eligible_issue(github, number, config["launcher"])
    if not issue:
        return "Issue is not eligible"
    column = github.read_card(number)[0]
    if expected_column and expected_column != column:
        return "Card moved while queued"
    for stage in (CONTRACT, PLAN):
        if column == stage.ready or (allow_resume and column == stage.active):
            return run_stage(github, config, issue, column, stage)
    return "No eligible stage"


def find_contract_issue_number(pull, writer):
    """Recognize a merged contract from the writer in the same repository."""
    if not pull["merged"] or pull["base"]["ref"] != "main":
        return None
    if pull["user"]["login"] != writer:
        return None
    source = pull["head"]["repo"]
    if not source or source["id"] != pull["base"]["repo"]["id"]:
        return None
    match = re.fullmatch(r"agent/demo-([1-9][0-9]*)-contract_author", pull["head"]["ref"])
    return int(match[1]) if match else None


def advance_merged_contract(github, config, pull_number):
    """Verify the live contract and its saved intent before starting the planner."""
    settings = config["launcher"]
    pull = github.repo(f"pulls/{pull_number}")
    number = find_contract_issue_number(pull, settings["writer"])
    if not number:
        return "Unrelated pull request"
    issue = read_eligible_issue(github, number, settings)
    if not issue or github.read_card(number)[0] != CONTRACT.active:
        return "Contract already handled or withdrawn"
    recorded = github.find_pull(CONTRACT.branch_name(number))
    if not recorded or recorded["number"] != pull_number or not recorded["merged_at"]:
        raise RuntimeError("Cannot verify the merged contract pull request")
    if not github.read_file("main", f"changes/{number}/intent.md"):
        raise RuntimeError("Missing merged intent")
    github.move_card(number, CONTRACT.active, PLAN.ready)
    return run_stage(github, config, issue, PLAN.ready, PLAN)


def run_stage(github, config, issue, column, stage):
    """Run at most one role and reuse its saved result if publication was interrupted."""
    settings = config["launcher"]
    number = issue["number"]
    branch = stage.branch_name(number)
    folder = f"changes/{number}"
    result_path = f"{folder}/{stage.role}-demo.md"
    if stage.role not in config["roles"]:
        raise RuntimeError("Rehearsal role missing from pipeline.toml")
    if github.find_pull(branch):
        return "Pull request already exists"

    intent = prepare_work_branch(github, issue, column, stage)
    if github.read_file(branch, result_path) is None:
        attempt = find_available_attempt(github, branch, folder, stage.role, settings)
        if not attempt:
            return "Retry delay has not elapsed"
        outcome, output = run_simulator(stage, intent, settings["timeout_seconds"])
        if outcome != "success":
            record_failure_and_stop(github, branch, number, attempt, outcome, settings)
        github.create_file(branch, result_path, output, f"Rehearse {stage.role} for #{number}")

    pull = github.open_draft(number, branch, stage.role)
    return f"Opened draft #{pull['number']}"


def prepare_work_branch(github, issue, column, stage):
    """Claim the card and preserve the original intent across retries."""
    number = issue["number"]
    branch = stage.branch_name(number)
    intent_path = f"changes/{number}/intent.md"
    intent = github.read_file(branch, intent_path)
    if intent is None:
        intent = github.read_file("main", intent_path)
    if intent is None:
        try:
            intent = format_validated_intent(issue)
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
    return intent


def format_validated_intent(issue):
    """Require each section shared by the Change and Bug forms exactly once."""
    body = (issue["body"] or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = FORM_HEADING.split(body)
    for heading in HEADINGS:
        answers = [text.strip() for title, text in zip(parts[1::2], parts[2::2]) if title == heading]
        if len(answers) != 1 or answers[0] in ("", "_No response_"):
            raise ValueError(f"Missing or ambiguous issue section: {heading}")
    return f"# {issue['title']}\n\n{body}\n"


def find_available_attempt(github, branch, folder, role, settings):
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


def record_failure_and_stop(github, branch, number, attempt, outcome, settings):
    """Save the outcome and retry time before failing the job."""
    failure_path, count = attempt
    failure = {"outcome": outcome, "retry_after": int(time.time()) + settings["retry_delay_seconds"]}
    github.create_file(branch, failure_path, json.dumps(failure), f"Record {outcome} for #{number}")
    if count > settings["retries"]:
        raise RuntimeError(f"Command {outcome}. Retries exhausted. Maintainer intervention required.")
    raise RuntimeError(f"Command {outcome}. Check the attempt record before dispatching again.")


def run_simulator(stage, intent, timeout):
    """Run only the trusted fixture in a fresh directory, never a command from the issue."""
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder)
        role = HERE.parent / "roles" / f"{stage.role}.md"
        (workspace / "role.md").write_bytes(role.read_bytes())
        (workspace / "intent.md").write_text(intent)
        command = [sys.executable, "-I", str(HERE / "simulate.py"), stage.role]
        outcome = run_command_with_timeout(command, workspace, timeout)
        if outcome != "success":
            return outcome, None
        try:
            output = (workspace / "result.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return "error", None
        return ("success", output) if output.strip() else ("error", None)


def run_command_with_timeout(command: list[str], workspace: Path, timeout_seconds: int) -> str:
    """Run one command without writer credentials and kill its process group on timeout."""
    try:
        process = subprocess.Popen(
            command,
            cwd=workspace,
            env={"PATH": os.environ.get("PATH", os.defpath)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, ValueError):
        return "error"

    try:
        return "success" if process.wait(timeout=timeout_seconds) == 0 else "error"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        return "timeout"


if __name__ == "__main__":
    main()
