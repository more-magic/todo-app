"""Launch one supervised agent role on a GitHub Actions runner.

The workflow checks out the pipeline and passes a scenario. The launcher picks
the next card from the board, checks the live issue, prepares the role's workspace
and opens a pull request. Claude Code runs inside Docker Sandbox, and the writer
credentials stay on the runner.
"""

import argparse
import os
import re
import sys
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from contract import open_contract_pull_request, remove_trailing_whitespace
from github import GitHub, IssueRefused

HERE = Path(__file__).resolve().parent
HEADINGS = ("Part", "Goal", "Out of scope", 'What "done" means', "Confirmed examples")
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
# Stages with a working role, in the order in which waiting cards are taken.
STAGES = (CONTRACT,)
BACKLOG = "Backlog"
DONE = "Done"


def main():
    """Connect the selected scenario to the runner's trusted settings and writer identity."""
    args = parse_arguments(sys.argv[1:])
    config = tomllib.loads((HERE.parents[1] / "pipeline.toml").read_text())
    github = GitHub(
        os.environ["GITHUB_REPOSITORY"],
        os.environ["GH_TOKEN"],
        config["launcher"]["project"],
        config["launcher"]["stage_field"],
    )
    print(run_scenario(github, config, args, os.environ["GITHUB_ACTOR"]))


def parse_arguments(arguments):
    """Parse the scenario and its issue or pull request number."""
    parser = argparse.ArgumentParser(description=__doc__)
    scenarios = parser.add_subparsers(dest="scenario", required=True)
    merged = scenarios.add_parser("contract-merged", help="Advance a merged contract to planning")
    merged.add_argument("--pr", required=True, type=int)
    opened = scenarios.add_parser("issue-opened", help="Put a new issue into the backlog")
    opened.add_argument("--issue", required=True, type=int)
    closed = scenarios.add_parser("issue-closed", help="Move a closed issue to Done")
    closed.add_argument("--issue", required=True, type=int)
    choose = scenarios.add_parser("select", help="Choose the next card and write it to the step output")
    choose.add_argument("--moved", type=int, help="Issue whose move started this run")
    live = scenarios.add_parser("run", help="Run a configured live role on a board-approved issue")
    live.add_argument("--role", required=True)
    live.add_argument("--issue", required=True, type=int)
    args = parser.parse_args(arguments)
    numbers = [vars(args).get(name) for name in ("pr", "issue", "moved")]
    if any(number is not None and number < 1 for number in numbers):
        parser.error("Expected a positive issue or pull request number")
    return args


def run_scenario(github, config, args, actor):
    """Handle one step of the workflow and describe its result."""
    if args.scenario == "contract-merged":
        return advance_merged_contract(github, config, args.pr)
    if args.scenario == "issue-opened":
        return put_new_issue_into_backlog(github, args.issue)
    if args.scenario == "issue-closed":
        return move_closed_issue_to_done(github, args.issue)
    if args.scenario == "select":
        return select_and_report_next_card(github, config, args.moved)
    return run_live_role(github, config, args.issue, args.role, actor)


def select_and_report_next_card(github, config, moved):
    """Choose the next card and pass its issue and role to the following workflow steps."""
    selected = select_next_card(github, config, moved)
    if not selected:
        return "No card is ready"
    number, role = selected
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"issue={number}\nrole={role}\n")
    return f"Selected #{number} for {role}"


def select_next_card(github, config, moved=None):
    """Return the topmost card that is approved and not blocked, together with its role."""
    cards = github.read_queue()
    for stage in STAGES:
        if config["roles"][stage.role].get("live") is not True:
            continue
        waiting = [card for card in cards if card["stage"] == stage.ready]
        selected = None
        for card in waiting:
            number = card["number"]
            if card["blockers"]:
                print(f"::notice::#{number} waits for " + "; ".join(card["blockers"]))
                continue
            # Once a card is selected, only the moved card still needs an answer for the person who moved it.
            if selected and number != moved:
                continue
            try:
                read_and_validate_approved_intent(github, config, number, stage)
            except (IssueRefused, ValueError) as refusal:
                if number == moved:
                    raise
                print(f"::warning::#{number} was not started: {refusal}")
                continue
            selected = selected or (number, stage.role)
        if selected:
            return selected
    return None


def put_new_issue_into_backlog(github, number):
    """Give a new issue its first stage, unless someone was faster."""
    if github.repo(f"issues/{number}")["state"] != "open":
        return "Issue was closed"
    if github.read_stage(number) is not None:
        return "Issue already has a stage"
    github.move_card(number, None, BACKLOG)
    # If the issue was closed just before this move, the run for the closing found no stage to change.
    if github.repo(f"issues/{number}")["state"] != "open":
        return move_closed_issue_to_done(github, number)
    return BACKLOG


def move_closed_issue_to_done(github, number):
    """Show a closed issue as done, whatever its stage was."""
    if github.repo(f"issues/{number}")["state"] != "closed":
        return "Issue was reopened"
    stage = github.read_stage(number)
    if stage is None:
        return "Issue has no stage"
    if stage != DONE:
        github.move_card(number, stage, DONE)
    return DONE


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


def locate_frozen_intent(number):
    """Return the branch and path that hold the approved text of an issue."""
    return f"agent/intent-{number}", f"changes/{number}/intent.md"


def read_and_validate_approved_intent(github, config, number, stage):
    """Return the approved issue text, or refuse it before anything is written."""
    intent = format_validated_intent(github.read_approved_issue(number, stage.ready))
    if stage == CONTRACT:
        choose_contract_folder(config, intent)
    if github.read_file(*locate_frozen_intent(number)) not in (None, intent):
        raise IssueRefused("Approved issue differs from the frozen intent. Review the saved branch.")
    return intent


def run_live_role(github, config, number, role, actor):
    """Verify the role's stage and frozen intent before starting the contract author."""
    settings = validate_live_role(config, role)
    column = github.read_stage(number)
    branch, path = locate_frozen_intent(number)
    if column == CONTRACT.ready:
        intent = read_and_validate_approved_intent(github, config, number, CONTRACT)
        github.start_branch(branch)
        if github.read_file(branch, path) is None:
            github.create_file(branch, path, intent, f"Freeze approved intent for #{number}")
        github.move_card(number, CONTRACT.ready, CONTRACT.active)
    elif column == CONTRACT.active:
        if actor != config["launcher"]["maintainer"]:
            return "Only the maintainer can resume work"
        intent = github.read_file(branch, path)
        if intent is None:
            raise RuntimeError("Missing frozen intent. Review and return the card to Ready for contract.")
        issue = github.repo(f"issues/{number}")
        if issue["state"] != "open" or "pull_request" in issue or format_validated_intent(issue) != intent:
            raise RuntimeError("Issue changed since approval. Review the frozen intent.")
    else:
        raise RuntimeError("Expected Ready for contract or Contract")
    return open_contract_pull_request(github, number, intent, choose_contract_folder(config, intent), settings)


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
    if issue["state"] != "open" or "pull_request" in issue or github.read_stage(number) != CONTRACT.active:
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
        answers = [text.strip() for title, text in zip(parts[1::2], parts[2::2], strict=True) if title == heading]
        if len(answers) != 1 or answers[0] in ("", "_No response_"):
            raise ValueError(f"Missing or ambiguous issue section: {heading}")
    return remove_trailing_whitespace(f"# {issue['title']}\n\n{body}")


def choose_contract_folder(config, intent):
    """Return the contract folder for the part of the project that the issue names, or refuse other parts."""
    sections = FORM_HEADING.split(intent)
    part = sections[sections.index("Part") + 1].strip()
    if part not in config["contracts"]:
        raise IssueRefused(
            "This part of the project gets no contract. Only these do: " + ", ".join(config["contracts"]) + ". "
            "Move the card back to the backlog and make the change without one."
        )
    return config["contracts"][part]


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
    return (
        unicodedata.category(character) in ("Cc", "Cf", "Co")
        or "\U000e0100" <= character <= "\U000e01ef"
        or character in HANGUL_FILLERS
    )


if __name__ == "__main__":
    main()
