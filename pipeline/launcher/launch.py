"""Launch one supervised agent role on a GitHub Actions runner.

The workflow checks out the pipeline and passes a scenario. The launcher checks
the live issue and board, prepares the role's workspace and publishes a draft PR.
Only a manual contract request starts Claude Code
inside Docker Sandbox. The writer credentials stay on the runner.
"""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import sys
import tomllib
import unicodedata

from contract import create_draft_contract_pull_request
from github import GitHub

HERE = Path(__file__).resolve().parent
HEADINGS = ("Goal", "Out of scope", 'What "done" means', "Confirmed examples")
# The Bug form has one optional field after the required answers.
FORM_HEADING = re.compile(r"^### (" + "|".join(map(re.escape, (*HEADINGS, "Caused by"))) + r")$", re.MULTILINE)

# A definition such as "[label]: target" does not render, so it can hide text, also inside a quote or list.
LINK_REFERENCE_DEFINITION = re.compile(r"^(?:[\s>*+-]|\d+[.)])*\[(?:\\.|[^\\\]])+\]:")
IMAGE = re.compile(r"!\[|<(?:img|picture|svg|video)(?![\w-])", re.IGNORECASE)
HANGUL_FILLERS = "\u115f\u1160\u3164\uffa0"


@dataclass(frozen=True)
class Stage:
    """Describe the board transition and the role that owns its output."""

    ready: str
    active: str
    role: str


CONTRACT = Stage("Ready for contract", "Contract", "contract_author")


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
    merged = scenarios.add_parser("contract-merged", help="Advance a merged contract to planning")
    merged.add_argument("--pr", required=True, type=int)
    live = scenarios.add_parser("run", help="Run a configured live role on a board-approved issue")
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
    return run_live_role(github, config, args.issue, args.role)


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
    column, project, item = github.read_card(number)
    branch = f"agent/intent-{number}"
    path = f"changes/{number}/intent.md"
    if column == CONTRACT.ready:
        issue = github.read_approved_issue(number, project["id"], item)
        intent = format_validated_intent(issue)
        github.start_branch(branch)
        saved = github.read_file(branch, path)
        if saved is None:
            github.create_file(branch, path, intent, f"Freeze approved intent for #{number}")
        elif saved != intent:
            raise RuntimeError("Approved issue differs from the frozen intent. Review the saved branch.")
        github.move_card(number, CONTRACT.ready, CONTRACT.active)
    elif column == CONTRACT.active:
        intent = github.read_file(branch, path)
        if intent is None:
            raise RuntimeError("Missing frozen intent. Review and return the card to Ready for contract.")
        issue = github.repo(f"issues/{number}")
        if issue["state"] != "open" or "pull_request" in issue or format_validated_intent(issue) != intent:
            raise RuntimeError("Issue changed since approval. Review the frozen intent.")
    else:
        raise RuntimeError("Expected Ready for contract or Contract")
    return create_draft_contract_pull_request(github, number, intent, settings)


def find_contract_issue_number(pull, writer):
    """Recognize a merged contract from the writer in the same repository."""
    if not pull["merged"] or pull["base"]["ref"] != "main":
        return None
    if pull["user"]["login"] != writer:
        return None
    source = pull["head"]["repo"]
    if not source or source["id"] != pull["base"]["repo"]["id"]:
        return None
    match = re.fullmatch(r"agent/contract-([1-9][0-9]*)", pull["head"]["ref"])
    return int(match[1]) if match else None


def advance_merged_contract(github, config, pull_number):
    """Verify the live contract and its saved intent before moving to Ready for coding."""
    settings = config["launcher"]
    pull = github.repo(f"pulls/{pull_number}")
    number = find_contract_issue_number(pull, settings["writer"])
    if not number:
        return "Unrelated pull request"
    issue = github.repo(f"issues/{number}")
    if issue["state"] != "open" or "pull_request" in issue or github.read_card(number)[0] != CONTRACT.active:
        return "Contract already handled or withdrawn"
    recorded = github.find_pull(f"agent/contract-{number}")
    if not recorded or recorded["number"] != pull_number or not recorded["merged_at"]:
        raise RuntimeError("Cannot verify the merged contract pull request")
    if not github.read_file("main", f"changes/{number}/intent.md"):
        raise RuntimeError("Missing merged intent")
    github.move_card(number, CONTRACT.active, "Ready for coding")
    return "Ready for coding"


def format_validated_intent(issue):
    """Refuse hidden content and images, then require each shared form section exactly once."""
    body = (issue["body"] or "").replace("\r\n", "\n").replace("\r", "\n")
    refuse_hidden_content_and_images(issue["title"], body)
    parts = FORM_HEADING.split(body)
    for heading in HEADINGS:
        answers = [text.strip() for title, text in zip(parts[1::2], parts[2::2]) if title == heading]
        if len(answers) != 1 or answers[0] in ("", "_No response_"):
            raise ValueError(f"Missing or ambiguous issue section: {heading}")
    return f"# {issue['title']}\n\n{body}\n"


def refuse_hidden_content_and_images(title, body):
    """Refuse hidden content or images, naming the kind and line without quoting the issue."""
    lines = [("title", title)]
    lines.extend((f"body line {number}", line) for number, line in enumerate(body.split("\n"), 1))
    for location, line in lines:
        problem = describe_hidden_content_or_image(line)
        if problem:
            raise ValueError(f"Issue {location} contains {problem}")


def describe_hidden_content_or_image(line):
    """Describe the first kind of hidden content or image in a line, or return None."""
    if "<!--" in line:
        return "an HTML comment. Remove it."
    if LINK_REFERENCE_DEFINITION.match(line):
        return "a link reference definition. Use inline links."
    for character in line:
        if is_invisible_or_control_character(character):
            return f"the invisible or control character U+{ord(character):04X}. Remove it."
    if IMAGE.search(line):
        return "an image. Images are not supported yet, so describe it in words."
    return None


def is_invisible_or_control_character(character):
    """Return whether a character is refused because a reader cannot see it."""
    # Tab is ordinary spacing and the zero width joiner (U+200D) builds emoji.
    if character in "\n\t\u200d":
        return False
    return (unicodedata.category(character) in ("Cc", "Cf", "Co")
            or "\U000e0100" <= character <= "\U000e01ef"
            or character in HANGUL_FILLERS)


if __name__ == "__main__":
    main()
