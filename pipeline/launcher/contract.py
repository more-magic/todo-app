"""Run a read-only contract author and publish only reviewed file types on a fresh branch."""

import ast
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_AUTHOR_SCRIPT = ROOT / "pipeline/sandbox/contract_author.sh"
CREDENTIALS = ("DOCKER_USERNAME", "DOCKER_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")


def parse_and_validate_contract_response(raw):
    """Validate Claude's response without executing it; return both files cleaned."""
    try:
        if len(raw) > 256_000:
            raise ValueError
        response = json.loads(raw)
        if response["is_error"] or response["subtype"] != "success":
            raise ValueError
        files = json.loads(response["result"])
        if set(files) != {"criteria", "tests"}:
            raise ValueError
        if not all(isinstance(value, str) and value.strip() for value in files.values()):
            raise ValueError
        tree = ast.parse(files["tests"])
        if not any(isinstance(node, ast.FunctionDef) and node.name.startswith("test_") for node in ast.walk(tree)):
            raise ValueError
    except (KeyError, ValueError, TypeError, SyntaxError, RecursionError):
        raise RuntimeError("Claude returned no valid contract and unittest module") from None
    tests = remove_trailing_whitespace(files["tests"])
    if ast.dump(ast.parse(tests)) != ast.dump(tree):
        raise RuntimeError("Generated tests contain a string with spaces at the end of a line")
    return remove_trailing_whitespace(files["criteria"]), tests


def remove_trailing_whitespace(text):
    """Remove spaces at the end of each line and end the text with one line break."""
    return "\n".join(line.rstrip() for line in text.rstrip().split("\n")) + "\n"


def run_contract_author(workspace, intent, settings):
    """Give the sandbox a credential-free checkout, role and frozen issue text."""
    env = {key: os.environ[key] for key in ("HOME", "PATH", *CREDENTIALS)}
    subprocess.run(
        ["git", "checkout-index", "--all", f"--prefix={workspace}/"], cwd=ROOT, check=True, env={"PATH": env["PATH"]}
    )
    inputs = workspace / ".contract-input"
    inputs.mkdir()
    (inputs / "intent.md").write_text(intent)
    (inputs / "role.md").write_bytes((ROOT / "pipeline/roles/contract_author.md").read_bytes())
    # A background sandbox process may inherit stdout. Wait for the driver, not pipe EOF.
    with tempfile.TemporaryFile() as output:
        subprocess.run(
            ["bash", str(CONTRACT_AUTHOR_SCRIPT), str(workspace), settings["model"]],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            timeout=settings["timeout_seconds"],
            check=True,
        )
        output.seek(0)
        return parse_and_validate_contract_response(output.read(256_001))


def scan_contract_files_for_secrets(files, directory):
    """Block publication if Gitleaks reports a secret or fails to complete."""
    directory.mkdir()
    for path, content in files.items():
        (directory / Path(path).name).write_text(content)
    rules = ROOT / "pipeline/checks/gitleaks.toml"
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "-v",
            f"{directory}:/out:ro",
            "-v",
            f"{rules}:/rules.toml:ro",
            "zricethezav/gitleaks:v8.24.3",
            "dir",
            "/out",
            "--config=/rules.toml",
            "--redact",
            "--no-banner",
        ],
        env={"PATH": os.environ["PATH"]},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )


def publish_contract_branch(github, branch, number, base, files):
    """Publish all contract files in one commit without updating an existing ref."""
    parent = github.repo(f"git/commits/{base}")
    entries = [dict(path=path, mode="100644", type="blob", content=text) for path, text in files.items()]
    tree = github.repo("git/trees", dict(base_tree=parent["tree"]["sha"], tree=entries))
    commit = github.repo(
        "git/commits", dict(message=f"Propose acceptance contract for #{number}", tree=tree["sha"], parents=[base])
    )
    github.repo("git/refs", dict(ref=f"refs/heads/{branch}", sha=commit["sha"]))


def comment_with_link_to_run(github, number):
    """Say on the issue that an agent run has started. A failure is only a warning, so the run goes on."""
    try:
        run = "{GITHUB_SERVER_URL}/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}".format_map(os.environ)
        text = f"The launcher started the contract author for this issue. [Follow the run]({run})."
        github.repo(f"issues/{number}/comments", dict(body=text))
    except Exception as error:
        print(f"::warning::Could not comment on #{number}: {type(error).__name__} {error}")


def open_contract_pull_request(github, number, intent, folder, settings):
    """Open a pull request from a saved contract branch, or run the author and publish a new one."""
    branch = f"agent/contract-{number}"
    if github.find_pull(branch):
        return "Contract pull request already exists"
    intent_path = f"changes/{number}/intent.md"
    criteria_path = f"{folder}/{number}/criteria.md"
    tests_path = f"{folder}/{number}/test_acceptance.py"
    saved = github.read_file(branch, intent_path)
    if saved is not None:
        if saved != intent or not all(github.read_file(branch, path) for path in (criteria_path, tests_path)):
            raise RuntimeError("Existing contract branch needs maintainer review")
    else:
        missing = [key for key in CREDENTIALS if not os.environ.get(key)]
        if missing:
            raise RuntimeError("Missing writer environment settings: " + ", ".join(missing))
        base = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, env={"PATH": os.environ["PATH"]}
        ).strip()
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary) / "workspace"
            workspace.mkdir()
            comment_with_link_to_run(github, number)
            criteria, tests = run_contract_author(workspace, intent, settings)
            files = {intent_path: intent, criteria_path: criteria, tests_path: tests}
            scan_contract_files_for_secrets(files, Path(temporary) / "publication")
            if github.read_stage(number) != "Contract":
                raise RuntimeError("Card moved while the contract author was running")
            publish_contract_branch(github, branch, number, base, files)
    pull = github.repo(
        "pulls",
        dict(
            head=branch,
            base="main",
            title=f"Review the acceptance contract for #{number}",
            body=f"Part of #{number}\n\nReview the criteria, assumptions and proposed "
            "tests together. The launcher has not executed the generated tests.",
        ),
    )
    return f"Opened contract pull request #{pull['number']}"
