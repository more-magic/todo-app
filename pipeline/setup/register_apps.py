#!/usr/bin/env python3
"""Connect a repository to the organisation's judge app and writer app. No private key is stored.

The organisation has one judge app and one writer app for all its repositories. The
workflows sign in as these apps with workload federation: GitHub Actions gives the job a
short-lived OIDC token, and a policy on the app decides which workflow runs it trusts.

For each app, the script:
- finds the app installed in the organisation by its name, through the slug GitHub makes of it.
  If there is none, it registers the app through GitHub's app manifest flow, and waits until the app is installed on
  selected repositories. The private key that GitHub makes at registration is dropped,
  never stored. If the app exists, the script checks it and stops on any difference;
- first creates the environment for each app in the repository if it is missing, and checks that
  only the default branch can use it: exactly one rule, of type branch, with the default branch's
  name. On any other rule it stops before registering anything, so that a person can review it;
- stores the app's client ID in its environment. A private key left there from before is deleted;
- prints the workload federation policy to add on the app's settings page. GitHub has no API
  for these policies, and an app can have at most 10, so budget two writer policies per repository during the launcher.

Steps that need a person in the browser: for a new app, click "Create GitHub App" and install
it; for every repository, add it to both installations and add the listed policies.

Needs gh (logged in as an owner of the organisation) and a browser signed in to GitHub. The
script prints the address of its registration page: open it in that browser. In a container
the page is served on the container's own address, so that a browser on the host can open it;
--listen picks another address. GitHub then sends the browser back to the script. If that page
cannot load, paste its whole address into the script's terminal.

Usage: register_apps.py [--listen ADDRESS] OWNER/REPO "JUDGE APP NAME" "WRITER APP NAME"
"""

import http.server
import json
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from html import escape
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent / "templates"
INSTALL_TIMEOUT_SECONDS = 30 * 60

# What each app's federation policy trusts: one workflow file, on the default branch, for selected events.
TRUSTED_WORKFLOWS = {
    "judge": {"workflow": ".github/workflows/judge.yml", "event": "pull_request_target"},
    "writer": {"workflow": ".github/workflows/open-pull-request.yml", "event": "workflow_dispatch"},
}


class SetupError(Exception):
    """A step of the setup failed."""


def main(argv):
    """Connect the repository named on the command line to both apps; return the exit code."""
    listen = default_listen_address()
    if len(argv) > 2 and argv[1] == "--listen":
        listen, argv = argv[2], argv[:1] + argv[3:]
    if len(argv) != 4 or argv[1].count("/") != 1:
        print((__doc__ or "").split("Usage: ")[1].strip(), file=sys.stderr)
        return 2
    repository, judge_name, writer_name = argv[1:]
    organisation = repository.split("/")[0]
    policies = []
    try:
        check_owner_is_organisation(organisation)
        default_branch = gh(["api", f"repos/{repository}", "--jq", ".default_branch"]).strip()
        roles = (("judge", judge_name), ("writer", writer_name))
        for role, _ in roles:  # first, so that nothing is registered for a repository with loose environments
            prepare_environment(repository, role, default_branch)
        for role, name in roles:
            print(f"\n--- The {role} app: {name}")
            installation = find_installation_by_slug(organisation, slug_from_name(name))
            if installation:
                check_existing_app(role, installation)
            else:
                installation = register_and_install_app(organisation, role, name, listen)
            store_client_id(repository, role, installation["client_id"])
            policies.append(describe_federation_policy(organisation, repository, default_branch, role, installation))
    except SetupError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("\n=== Two steps in the browser, then run github-settings.sh " + repository)
    print("\n\n".join(policies))
    return 0


def register_and_install_app(organisation, role, name, listen):
    """Register a new app, drop its private key, and wait until it is installed; return the installation."""
    template = read_app_template(role)
    manifest = build_manifest(organisation, name, template, redirect_url=None)
    app = run_manifest_flow(organisation, manifest, listen)
    app.pop("pem", None)  # never stored: the workflows sign in with workload federation
    check_app_matches_manifest(app, manifest)
    print(f"Registered: {app['html_url']}")
    return wait_for_installation(organisation, app)


def check_existing_app(role, installation):
    """Compare an installed app with what the pipeline needs; raise SetupError on any difference."""
    print(f"{installation['app_slug']} is installed in the organisation already; checking it")
    problems = find_app_problems(
        expected=read_app_template(role),
        installation=installation,
        visible_without_login=app_visible_without_login(installation["app_slug"]),
    )
    if problems:
        raise SetupError(
            f"{installation['app_slug']} differs from what the pipeline needs:\n  - "
            + "\n  - ".join(problems)
            + "\nFix these in the app's settings on GitHub, or delete the app and run this script again."
        )
    print(
        f"{installation['app_slug']} matches. Not checked: the webhook, which repositories it reaches, "
        "and its federation policies; GitHub shows these only in the browser."
    )


# --- Pieces without side effects ---


def slug_from_name(name):
    """Return the slug GitHub makes from an app name: lower case, with a dash for every run of other characters."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug or len(name) > 34:
        raise SetupError(f"app name {name!r}: GitHub needs 1 to 34 characters, with letters or digits")
    return slug


def find_app_problems(expected, installation, visible_without_login):
    """Return every difference between an installed app and what the pipeline needs, in plain words."""
    problems = []
    if visible_without_login:
        problems.append("the app is public; workload federation needs a private app")
    if installation["permissions"] != expected["default_permissions"]:
        problems.append(f"permissions are {installation['permissions']}, expected {expected['default_permissions']}")
    if sorted(installation["events"]) != sorted(expected["default_events"]):
        problems.append(f"events are {installation['events']}, expected {expected['default_events']}")
    if installation["repository_selection"] != "selected":
        problems.append("it is installed on all repositories; it must be on selected repositories only")
    return problems


def find_environment_problems(deployment_policy, branch_policies, default_branch):
    """Return every rule that lets more than the default branch use an environment, in plain words."""
    if deployment_policy is None:
        return ["every branch and tag can use it"]
    if deployment_policy.get("protected_branches") or not deployment_policy.get("custom_branch_policies"):
        return ["it follows protected branches instead of a list of branches"]
    problems = [
        f"a {policy.get('type', 'branch')} rule {policy['name']!r}"
        for policy in branch_policies
        if (policy.get("type", "branch"), policy["name"]) != ("branch", default_branch)
    ]
    if not any(
        (policy.get("type", "branch"), policy["name"]) == ("branch", default_branch) for policy in branch_policies
    ):
        problems.append(f"no branch rule for {default_branch}")
    elif len(branch_policies) - len(problems) > 1:
        problems.append(f"more than one branch rule for {default_branch}")
    return problems


def read_app_template(role):
    """Return the description, permissions and events for the app of this role."""
    return json.loads((TEMPLATES / f"app-{role}.json").read_text(encoding="utf-8"))


def build_manifest(organisation, name, template, redirect_url):
    """Return the app manifest: private, webhook off, the template's permissions and events."""
    homepage = f"https://github.com/{organisation}"
    return {
        "name": name,
        "url": homepage,
        "description": template["description"],
        "public": False,
        "hook_attributes": {"url": homepage, "active": False},
        "redirect_url": redirect_url,
        "default_permissions": template["default_permissions"],
        "default_events": template["default_events"],
    }


def check_app_matches_manifest(app, manifest):
    """Raise SetupError if GitHub registered other permissions or events than the manifest asked for."""
    if app["permissions"] != manifest["default_permissions"]:
        raise SetupError(
            f"{app['slug']}: permissions are {app['permissions']}, expected {manifest['default_permissions']}"
        )
    if sorted(app["events"]) != sorted(manifest["default_events"]):
        raise SetupError(f"{app['slug']}: events are {app['events']}, expected {manifest['default_events']}")


def describe_federation_policy(organisation, repository, default_branch, role, installation):
    """Return the steps that add the workload federation policy and the repository for one app."""
    trusted = TRUSTED_WORKFLOWS[role]
    slug = installation["app_slug"]
    launcher = ""
    if role == "writer":
        launcher = f"""
  3. For the supervised launcher, add a separate policy for {repository}:
       Workflow file:   .github/workflows/launcher.yml
       Branch:          {default_branch}
       Trigger events:  Selected events, only issues, pull_request and workflow_dispatch
       Extra claim:     environment = writer"""
    return f"""The {role} app, {slug}:
  1. Add {repository} to the installation: {installation["html_url"]}
  2. Add a workload federation policy: https://github.com/organizations/{organisation}/settings/apps/{slug}
     Credentials, Workload federation tab, New policy. Issuer: keep GitHub Actions.
       Repository:      {repository}
       Workflow file:   {trusted["workflow"]}
       Branch:          {default_branch}
       Trigger events:  Selected events, only {trusted["event"]}
       Extra claim:     environment = {role}
     If the first run cannot sign in, remove the extra claim: the environment may not be in the token.
     Its branch rule still applies either way.{launcher}"""


def code_from_redirect(address, state):
    """Return the code from GitHub's redirect address, or None if it is not the redirect for this state."""
    query = urllib.parse.parse_qs(urllib.parse.urlparse(address.strip()).query)
    if query.get("state") == [state] and query.get("code"):
        return query["code"][0]
    return None


def build_form_page(organisation, manifest, state):
    """Return the local page that sends the manifest to GitHub."""
    action = f"https://github.com/organizations/{organisation}/settings/apps/new?state={state}"
    return f"""<!DOCTYPE html><meta charset="utf-8"><title>Register {escape(manifest["name"])}</title>
<form action="{escape(action)}" method="post">
<input type="hidden" name="manifest" value="{escape(json.dumps(manifest))}">
<p>This sends the settings of the app <b>{escape(manifest["name"])}</b> to GitHub.</p>
<button type="submit">Continue to GitHub</button></form>
<script>document.forms[0].submit()</script>"""


# --- Steps on GitHub ---


def check_owner_is_organisation(owner):
    """Raise SetupError unless the owner is an organisation; only organisations can hold the board."""
    if gh(["api", f"users/{owner}", "--jq", ".type"]).strip() != "Organization":
        raise SetupError(f"{owner} is not an organisation")


def app_visible_without_login(name):
    """Return True if anyone can see the app, which means it is public."""
    try:
        get_json(f"https://api.github.com/apps/{name}", token=None)
        return True
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise SetupError(f"could not check whether {name} is public: {error}") from error


def find_installation_by_slug(organisation, slug):
    """Return the installation in the organisation of the app with this slug, or None."""
    lines = gh(["api", f"orgs/{organisation}/installations", "--paginate", "--jq", ".installations[]"]).splitlines()
    return next((i for i in map(json.loads, lines) if i["app_slug"] == slug), None)


def prepare_environment(repository, role, default_branch):
    """Create the role's environment if it is missing, then check that only the default branch can use it."""
    path = f"repos/{repository}/environments/{role}"
    if not gh_succeeds(["api", path, "--silent"]):
        gh(
            ["api", "-X", "PUT", path, "--silent", "--input", "-"],
            stdin=json.dumps(
                {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
            ),
        )
        gh(
            [
                "api",
                "-X",
                "POST",
                f"{path}/deployment-branch-policies",
                "-f",
                f"name={default_branch}",
                "-f",
                "type=branch",
                "--silent",
            ]
        )
        print(f"Environment {role}: created, for the branch {default_branch} only.")
    deployment_policy = json.loads(gh(["api", path, "--jq", ".deployment_branch_policy"]) or "null")
    lines = gh(["api", "--paginate", f"{path}/deployment-branch-policies", "--jq", ".branch_policies[]"]).splitlines()
    problems = find_environment_problems(deployment_policy, [json.loads(line) for line in lines], default_branch)
    if problems:
        raise SetupError(
            f"the environment {role} can be used by more than the branch {default_branch}:\n  - "
            + "\n  - ".join(problems)
            + "\nReview and remove these rules in the repository's environment settings, then run this script again."
        )
    print(f"Environment {role}: only the branch {default_branch} can use it.")


def read_pasted_redirect(state, received, done):
    """Read addresses pasted in the terminal until one is GitHub's redirect for this registration."""
    for line in sys.stdin:
        code = code_from_redirect(line, state)
        if code:
            received["code"] = code
            done.set()
            return
        print("That is not the address GitHub sent back for this app; paste the whole address.")


def store_client_id(repository, role, client_id):
    """Store the app's client ID in the role's environment, and delete a private key left there from before."""
    gh(["variable", "set", f"{role.upper()}_CLIENT_ID", "--repo", repository, "--env", role, "--body", client_id])
    old_key = f"{role.upper()}_PRIVATE_KEY"
    if old_key in gh(["api", f"repos/{repository}/environments/{role}/secrets", "--jq", ".secrets[].name"]).split():
        gh(["secret", "delete", old_key, "--repo", repository, "--env", role])
        print(f"Deleted the secret {old_key}: it is no longer used.")
    print(f"Environment {role}: {role.upper()}_CLIENT_ID is {client_id}.")


def wait_for_installation(organisation, app):
    """Open the installation page, and wait until the app is installed on selected repositories."""
    page = f"{app['html_url']}/installations/new"
    print(f"In the browser: choose 'Only select repositories', pick the repository, click Install. Page: {page}")
    webbrowser.open(page)
    warned = False
    deadline = time.monotonic() + INSTALL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        installation = find_installation_by_slug(organisation, app["slug"])
        if installation and installation["repository_selection"] == "selected":
            print("Installed on selected repositories.")
            return installation
        if installation and not warned:
            print(f"Not yet right: it is installed on all repositories. Change it at {installation['html_url']}")
            warned = True
        time.sleep(5)
    raise SetupError(f"{app['slug']} was not installed on selected repositories within 30 minutes")


def run_manifest_flow(organisation, manifest, listen):
    """Let the person create the app on GitHub, and return the app as GitHub's conversion gives it."""
    state = secrets.token_urlsafe(24)
    received = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        """Serves the form page, then takes GitHub's answer."""

        def do_GET(self):
            """Answer the browser: the form page at /, the end page at /done."""
            url = urllib.parse.urlparse(self.path)
            if url.path == "/":
                self.reply(build_form_page(organisation, manifest, state))
            elif url.path == "/done":
                query = urllib.parse.parse_qs(url.query)
                if query.get("state") != [state] or "code" not in query:
                    self.reply("Unexpected answer; this page was not opened by GitHub.", status=400)
                    return
                received["code"] = query["code"][0]
                self.reply("The app is created. You can close this page and go back to the terminal.")
                done.set()
            else:
                self.reply("Not found", status=404)

        def reply(self, text, status=200):
            """Send a small HTML page."""
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            """Keep the terminal quiet."""

    server = http.server.HTTPServer((listen, 0), Handler)
    port = server.server_address[1]
    manifest["redirect_url"] = f"http://{listen}:{port}/done"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page = f"http://{listen}:{port}/"
    print(f"In the browser: check the name and click 'Create GitHub App'. If no page opened, open {page}")
    if listen == "127.0.0.1":
        webbrowser.open(page)
    if sys.stdin.isatty():
        print("If GitHub's page after 'Create GitHub App' cannot load, paste its whole address here and press Enter.")
        threading.Thread(target=read_pasted_redirect, args=(state, received, done), daemon=True).start()
    if not done.wait(timeout=55 * 60):  # GitHub's code is valid for one hour
        server.shutdown()
        raise SetupError("no answer from GitHub within 55 minutes")
    server.shutdown()
    return post_json(f"https://api.github.com/app-manifests/{received['code']}/conversions", token=None)


# --- Helpers ---


def default_listen_address():
    """Return where to serve the registration page: this computer, or in a container the container's own address."""
    if Path("/.dockerenv").exists():
        return socket.gethostbyname(socket.gethostname())  # the host can reach it, unlike the container's 127.0.0.1
    return "127.0.0.1"


def gh_succeeds(arguments):
    """Return True if the gh command with these arguments succeeds."""
    return subprocess.run(["gh", *arguments], capture_output=True).returncode == 0


def gh(arguments, stdin=None):
    """Run the gh command with these arguments and return its output; raise SetupError on failure."""
    return run(["gh", *arguments], stdin=stdin)


def run(command, stdin=None):
    """Run a command and return its output; raise SetupError if it fails."""
    result = subprocess.run(command, input=None if stdin is None else stdin.encode(), capture_output=True)
    if result.returncode != 0:
        raise SetupError(f"{command[0]} {command[1]} failed: {result.stderr.decode().strip()}")
    return result.stdout.decode()


def get_json(url, token):
    """Send a GET request to GitHub's API and return the answer as JSON."""
    return request_json("GET", url, token)


def post_json(url, token):
    """Send an empty POST request to GitHub's API and return the answer as JSON."""
    return request_json("POST", url, token)


def request_json(method, url, token):
    """Send one request to GitHub's API, signed in with the token if there is one."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = b"" if method == "POST" else None
    # Every caller passes a fixed https address of GitHub's API.
    request = urllib.request.Request(url, method=method, headers=headers, data=data)  # noqa: S310
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
