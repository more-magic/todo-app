#!/usr/bin/env python3
"""Register the judge app and the writer app for one repository, and store their keys.

For each app the script creates a GitHub environment that only the default branch can
use, registers the app through GitHub's app manifest flow, stores the app's client ID
and private key in that environment, and waits until the app is installed on this one
repository only. The private key goes straight from GitHub into the secret; it is never
shown and never kept in a file after the script ends.

Two steps need a person in the browser, for each app: click "Create GitHub App", then
install the app on this repository only. The script opens both pages and waits.

If the environment already holds the client ID of an installed app, the script does not
register that app again. It checks the app instead, and stops with a list of every difference from what
the pipeline needs. Apps are found by their client ID, never by name, so they can be renamed.

Needs gh (logged in as an owner of the organisation), openssl and a browser on this computer.

Usage: register_apps.py OWNER/REPO JUDGE_APP_NAME WRITER_APP_NAME
"""

import base64
import re
import http.server
import json
import os
import secrets
import subprocess
import sys
import tempfile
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


class SetupError(Exception):
    """A step of the registration failed."""


def main(argv):
    """Register both apps for the repository named on the command line; return the exit code."""
    if len(argv) != 4 or argv[1].count("/") != 1:
        print(__doc__.split("Usage: ")[1].strip(), file=sys.stderr)
        return 2
    repository, judge_name, writer_name = argv[1:]
    try:
        check_owner_is_organisation(repository.split("/")[0])
        for role, name in (("judge", judge_name), ("writer", writer_name)):
            environment = read_environment(repository, role)
            client_id = (environment or {}).get("variables", {}).get(f"{role.upper()}_CLIENT_ID")
            if client_id and find_installation(repository.split("/")[0], client_id):
                check_existing_app(repository, role, client_id, environment)
            else:
                check_app_name(name)
                register_app(repository, role, name)
    except SetupError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Both apps are ready. Now run github-settings.sh {repository}")
    return 0


def register_app(repository, role, name):
    """Run every step for one app: environment, registration, key, installation."""
    print(f"\n--- The {role} app: {name}")
    create_environment(repository, role)
    manifest = build_manifest(repository, name, read_app_template(role), redirect_url=None)
    app = run_manifest_flow(repository.split("/")[0], manifest)
    check_app_matches_manifest(app, manifest)
    print(f"Registered: {app['html_url']}")
    store_client_id_and_key(repository, role, app)
    with private_key_file(app["pem"]) as key_file:
        wait_for_installation_on_repository_only(repository, app, key_file)
    print(f"Installed on {repository} only.")


def check_existing_app(repository, role, client_id, environment):
    """Compare an existing app and its environment with what the pipeline needs; raise SetupError on any difference."""
    installation = find_installation(repository.split("/")[0], client_id)
    name = installation["app_slug"] if installation else f"the app with client ID {client_id}"
    print(f"\n--- The {role} app: {name} is in the environment already; checking it")
    problems = find_app_problems(
        expected=read_app_template(role),
        installation=installation,
        visible_without_login=bool(installation) and app_visible_without_login(installation["app_slug"]),
        environment=environment,
        client_id=client_id,
        role=role,
    )
    if problems:
        raise SetupError(f"{name} differs from what the pipeline needs:\n  - " + "\n  - ".join(problems)
                         + "\nFix these in the app's settings on GitHub, or delete the app and run this script again.")
    print(f"{name} matches. Not checked: the webhook, and which repositories a selected installation reaches.")


# --- Pieces without side effects ---


def check_app_name(name):
    """Raise SetupError unless the name is lower case letters, digits and dashes, so that it is also the slug."""
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        raise SetupError(f"app name {name!r}: use lower case letters, digits and dashes only")


def find_app_problems(expected, installation, visible_without_login, environment, client_id, role):
    """Return every difference between an existing app and what the pipeline needs, in plain words."""
    problems = []
    if visible_without_login:
        problems.append("the app is public; it must be installable only on this account")
    if installation is None:
        problems.append("no app with this client ID is installed in the organisation; it may have been deleted. "
                        f"Delete the variable {role.upper()}_CLIENT_ID to register a new one")
    else:
        if installation["permissions"] != expected["default_permissions"]:
            problems.append(f"permissions are {installation['permissions']}, expected {expected['default_permissions']}")
        if sorted(installation["events"]) != sorted(expected["default_events"]):
            problems.append(f"events are {installation['events']}, expected {expected['default_events']}")
        if installation["repository_selection"] != "selected":
            problems.append("it is installed on all repositories; it must be on this repository only")
    if environment is None:
        problems.append(f"the environment {role} does not exist")
    else:
        if environment["branches"] != [environment["default_branch"]]:
            problems.append(f"the environment {role} can be used from {environment['branches'] or 'every branch'}, "
                            f"not only from {environment['default_branch']}")
        if environment["variables"].get(f"{role.upper()}_CLIENT_ID") != client_id:
            problems.append(f"the environment {role} does not hold this app's client ID as {role.upper()}_CLIENT_ID")
        if f"{role.upper()}_PRIVATE_KEY" not in environment["secrets"]:
            problems.append(f"the environment {role} holds no {role.upper()}_PRIVATE_KEY")
    return problems


def read_app_template(role):
    """Return the description, permissions and events for the app of this role."""
    return json.loads((TEMPLATES / f"app-{role}.json").read_text(encoding="utf-8"))


def build_manifest(repository, name, template, redirect_url):
    """Return the app manifest: private, webhook off, the template's permissions and events."""
    homepage = f"https://github.com/{repository}"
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
        raise SetupError(f"{app['slug']}: permissions are {app['permissions']}, expected {manifest['default_permissions']}")
    if sorted(app["events"]) != sorted(manifest["default_events"]):
        raise SetupError(f"{app['slug']}: events are {app['events']}, expected {manifest['default_events']}")


def describe_installation_problem(installation, repository_names, repository):
    """Return what is wrong with an installation, or None if it covers this repository only."""
    if installation["repository_selection"] != "selected":
        return "it is installed on all repositories; choose 'Only select repositories'"
    if repository_names != [repository]:
        return f"it can reach {repository_names or 'no repository'}; it must reach {repository} only"
    return None


def build_jwt(app_id, key_file, now):
    """Return a JSON Web Token that signs in as the app for ten minutes."""
    def encode(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")
    header = encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = encode(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode())
    signed = header + b"." + claims
    signature = run(["openssl", "dgst", "-sha256", "-sign", key_file], stdin=signed, binary=True)
    return (signed + b"." + encode(signature)).decode()


def build_form_page(organisation, manifest, state):
    """Return the local page that sends the manifest to GitHub."""
    action = f"https://github.com/organizations/{organisation}/settings/apps/new?state={state}"
    return f"""<!DOCTYPE html><meta charset="utf-8"><title>Register {escape(manifest['name'])}</title>
<form action="{escape(action)}" method="post">
<input type="hidden" name="manifest" value="{escape(json.dumps(manifest))}">
<p>This sends the settings of the app <b>{escape(manifest['name'])}</b> to GitHub.</p>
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


def find_installation(organisation, client_id):
    """Return the installation in the organisation of the app with this client ID, or None."""
    lines = gh(["api", f"orgs/{organisation}/installations", "--paginate", "--jq", ".installations[]"]).splitlines()
    return next((i for i in map(json.loads, lines) if i["client_id"] == client_id), None)


def read_environment(repository, role):
    """Return the environment's branches, variables and secret names, or None if it does not exist."""
    if subprocess.run(["gh", "api", f"repos/{repository}/environments/{role}", "--silent"],
                      capture_output=True).returncode != 0:
        return None
    path = f"repos/{repository}/environments/{role}"
    policy = json.loads(gh(["api", path, "--jq", ".deployment_branch_policy"]) or "null")
    branches = []
    if policy and policy.get("custom_branch_policies"):
        branches = gh(["api", f"{path}/deployment-branch-policies", "--jq", ".branch_policies[].name"]).split()
    variables = json.loads(gh(["api", f"{path}/variables", "--jq", "[.variables[] | {(.name): .value}] | add // {}"]))
    secrets_ = gh(["api", f"{path}/secrets", "--jq", ".secrets[].name"]).split()
    return {"branches": branches, "variables": variables, "secrets": secrets_,
            "default_branch": gh(["api", f"repos/{repository}", "--jq", ".default_branch"]).strip()}


def create_environment(repository, role):
    """Create the environment for this role's key, usable only from the default branch."""
    default_branch = gh(["api", f"repos/{repository}", "--jq", ".default_branch"]).strip()
    gh(["api", "-X", "PUT", f"repos/{repository}/environments/{role}", "--silent", "--input", "-"],
       stdin=json.dumps({"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}))
    policies = gh(["api", f"repos/{repository}/environments/{role}/deployment-branch-policies",
                   "--jq", ".branch_policies[].name"]).split()
    if default_branch not in policies:
        gh(["api", "-X", "POST", f"repos/{repository}/environments/{role}/deployment-branch-policies",
            "-f", f"name={default_branch}", "-f", "type=branch", "--silent"])
    print(f"Environment {role}: only {default_branch} can use it.")


def run_manifest_flow(organisation, manifest):
    """Let the person create the app on GitHub, and return the app with its private key."""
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

        def log_message(self, *args):
            """Keep the terminal quiet."""

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    manifest["redirect_url"] = f"http://127.0.0.1:{port}/done"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page = f"http://127.0.0.1:{port}/"
    print(f"In the browser: check the name and click 'Create GitHub App'. If no page opened, open {page}")
    webbrowser.open(page)
    if not done.wait(timeout=55 * 60):  # GitHub's code is valid for one hour
        server.shutdown()
        raise SetupError("no answer from GitHub within 55 minutes")
    server.shutdown()
    return post_json(f"https://api.github.com/app-manifests/{received['code']}/conversions", token=None)


def store_client_id_and_key(repository, role, app):
    """Store the app's client ID as a variable and its private key as a secret in the environment."""
    gh(["variable", "set", f"{role.upper()}_CLIENT_ID", "--repo", repository, "--env", role,
        "--body", app["client_id"]])
    gh(["secret", "set", f"{role.upper()}_PRIVATE_KEY", "--repo", repository, "--env", role],
       stdin=app["pem"])
    print(f"Stored {role.upper()}_CLIENT_ID and {role.upper()}_PRIVATE_KEY in the environment {role}.")


def private_key_file(pem):
    """Return a temporary file holding the key, readable only by this user and deleted afterwards."""
    handle = tempfile.NamedTemporaryFile("w", suffix=".pem")  # created with mode 600, deleted on close
    handle.write(pem)
    handle.flush()

    class KeyFile:
        """Context manager that yields the file's path and deletes the file at the end."""

        def __enter__(self):
            """Return the path of the key file."""
            return handle.name

        def __exit__(self, *error):
            """Delete the key file."""
            handle.close()

    return KeyFile()


def wait_for_installation_on_repository_only(repository, app, key_file):
    """Open the installation page, and wait until the app is installed on this repository only."""
    page = f"{app['html_url']}/installations/new"
    print(f"In the browser: choose 'Only select repositories', pick {repository}, click Install. Page: {page}")
    webbrowser.open(page)
    owner = repository.split("/")[0]
    last_problem = None
    deadline = time.monotonic() + INSTALL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        jwt = build_jwt(app["id"], key_file, int(time.time()))
        installations = [i for i in get_json("https://api.github.com/app/installations", jwt)
                         if i["account"]["login"].lower() == owner.lower()]
        if installations:
            installation = installations[0]
            token = post_json(f"https://api.github.com/app/installations/{installation['id']}/access_tokens", jwt)["token"]
            names = [r["full_name"] for r in get_json("https://api.github.com/installation/repositories", token)["repositories"]]
            problem = describe_installation_problem(installation, names, repository)
            if problem is None:
                return
            if problem != last_problem:
                print(f"Not yet right: {problem}. Change it at {installation['html_url']}")
                last_problem = problem
        time.sleep(5)
    raise SetupError(f"{app['slug']} was not installed on {repository} only within 30 minutes")


# --- Helpers ---


def gh(arguments, stdin=None):
    """Run the gh command with these arguments and return its output; raise SetupError on failure."""
    return run(["gh", *arguments], stdin=stdin)


def run(command, stdin=None, binary=False):
    """Run a command and return its output; raise SetupError if it fails."""
    data = stdin if binary or stdin is None else stdin.encode()
    result = subprocess.run(command, input=data, capture_output=True)
    if result.returncode != 0:
        raise SetupError(f"{command[0]} {command[1]} failed: {result.stderr.decode().strip()}")
    return result.stdout if binary else result.stdout.decode()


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
    request = urllib.request.Request(url, method=method, headers=headers, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
