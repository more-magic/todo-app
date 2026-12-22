"""GitHub operations for a single supervised launcher run."""

import base64
import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


MAINTAINER_ROLES = ("maintain", "admin")

BOARD = """
query($owner:String!, $repo:String!, $project:Int!, $issue:Int!) {
  organization(login:$owner) {
    projectV2(number:$project) {
      id
      field(name:"Status") {
        ... on ProjectV2SingleSelectField { id options { id name } }
      }
    }
  }
  repository(owner:$owner, name:$repo) {
    issue(number:$issue) {
      projectItems(first:100) {
        nodes {
          id project { id }
          fieldValueByName(name:"Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
        }
      }
    }
  }
}
"""

MOVE = """
mutation($input:UpdateProjectV2ItemFieldValueInput!) {
  updateProjectV2ItemFieldValue(input:$input) { projectV2Item { id } }
}
"""


class GitHub:
    """Use the writer identity only on the host."""

    def __init__(self, repository, token, project):
        """Bind requests to one repository and organization project."""
        self.repository = repository
        self.token = token
        self.project = project

    def request(self, path, data=None, method=None):
        """Send JSON without printing issue text, responses or credentials."""
        url = "https://api.github.com/" + path
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        payload = None if data is None else json.dumps(data).encode()
        with urlopen(Request(url, payload, headers, method=method), timeout=30) as response:
            return json.load(response)

    def graphql(self, query, variables):
        """Reject partial GraphQL responses, including permission failures."""
        result = self.request("graphql", {"query": query, "variables": variables})
        if result.get("errors"):
            operation = "move card" if query == MOVE else "read card"
            error_type = result["errors"][0].get("type")
            hint = {
                "FORBIDDEN": "check writer project access",
                "NOT_FOUND": "check the project number and issue visibility",
                "RATE_LIMITED": "retry when the API rate limit resets",
            }.get(error_type, "check writer project access and board fields")
            raise RuntimeError(f"Cannot {operation} on project {self.project}: {hint}")
        return result["data"]

    def read_approved_issue(self, number, project_id, item_id):
        """Read the issue and verify its most recent board approval before freezing it."""
        owner, repo = self.repository.split("/")
        query = """
        query($owner:String!, $repo:String!, $number:Int!, $item:ID!) {
          node(id:$item) {
            ... on ProjectV2Item {
              fieldValueByName(name:"Status") {
                ... on ProjectV2ItemFieldSingleSelectValue { name updatedAt }
              }
            }
          }
          repository(owner:$owner, name:$repo) {
            issue(number:$number) {
              number title body state lastEditedAt createdAt
              author { __typename login }
              timelineItems(last:100, itemTypes:[PROJECT_V2_ITEM_STATUS_CHANGED_EVENT, RENAMED_TITLE_EVENT]) {
                nodes {
                  __typename
                  ... on ProjectV2ItemStatusChangedEvent {
                    project { id } actor { __typename login } status wasAutomated createdAt
                  }
                  ... on RenamedTitleEvent { createdAt }
                }
              }
            }
          }
        }
        """
        data = self.graphql(query, dict(owner=owner, repo=repo, number=number, item=item_id))
        issue = data["repository"]["issue"]
        status = (data["node"] or {}).get("fieldValueByName")
        if not issue or issue["state"] != "OPEN" or not status or status["name"] != "Ready for contract":
            raise RuntimeError("Issue is no longer ready for contract")
        events = issue["timelineItems"]["nodes"]
        move = next((event for event in reversed(events)
                     if event and (event.get("project") or {}).get("id") == project_id), None)
        if (not move or move["status"] != status["name"] or move["wasAutomated"]
                or (move["actor"] or {}).get("__typename") != "User"
                or move["createdAt"] < status["updatedAt"]):
            raise RuntimeError("Cannot verify a human move into Ready for contract")
        edits = [issue["lastEditedAt"] or issue["createdAt"]]
        edits.extend(event["createdAt"] for event in events
                     if event and event["__typename"] == "RenamedTitleEvent")
        if max(edits) >= status["updatedAt"]:
            raise RuntimeError("Issue changed since approval. Review it and move it back into Ready for contract.")
        self.require_maintainer_author_and_mover(issue["author"], move["actor"])
        return issue

    def require_maintainer_author_and_mover(self, author, mover):
        """Refuse unless the human author and the human mover are both maintainers or admins."""
        # The caller has already verified that the mover is a human user.
        if not author or author["__typename"] != "User" or not self.has_maintainer_role(author["login"]):
            raise RuntimeError("The issue author is not a human user with the maintain or admin role. "
                               "A maintainer should rewrite the report as a new issue.")
        if mover["login"] != author["login"] and not self.has_maintainer_role(mover["login"]):
            raise RuntimeError("The person who moved the card does not have the maintain or admin role. "
                               "A maintainer should review the issue, move the card out "
                               "and move it back into Ready for contract.")

    def has_maintainer_role(self, login):
        """Return whether the user's repository role is maintain or admin."""
        try:
            result = self.repo(f"collaborators/{quote(login, safe='')}/permission")
        except HTTPError as error:
            if error.code == 404:
                return False
            raise
        # The legacy "permission" field reports maintain as write, so read "role_name".
        return result["role_name"] in MAINTAINER_ROLES

    def read_card(self, number):
        """Locate the issue on the configured project and read the current column."""
        owner, repo = self.repository.split("/")
        data = self.graphql(BOARD, dict(owner=owner, repo=repo, project=self.project, issue=number))
        project = (data["organization"] or {}).get("projectV2")
        if not project:
            raise RuntimeError("Cannot read the configured organization project")
        issue = (data["repository"] or {}).get("issue")
        if not issue:
            raise RuntimeError(f"Cannot read issue #{number} in {self.repository}")
        if not project.get("field") or "options" not in project["field"]:
            raise RuntimeError(f"Project {self.project} needs a single-select Status field")
        items = issue["projectItems"]["nodes"]
        for item in items:
            if item and item["project"] and item["project"]["id"] == project["id"]:
                status = (item["fieldValueByName"] or {}).get("name")
                return status, project, item["id"]
        raise RuntimeError("Issue not found on the configured project")

    def move_card(self, number, expected, target):
        """Recheck the column before writing and verify the move before doing more work."""
        current, project, item = self.read_card(number)
        if current != expected:
            raise RuntimeError("Card changed before the move")
        field = project["field"]
        options = {option["name"]: option["id"] for option in field["options"]}
        if target not in options:
            raise RuntimeError(f"Project {self.project} has no Status option named {target!r}")
        self.graphql(MOVE, {"input": dict(projectId=project["id"], itemId=item, fieldId=field["id"],
                                          value={"singleSelectOptionId": options[target]})})
        if self.read_card(number)[0] != target:
            raise RuntimeError("Could not verify the card move")

    def repo(self, path, data=None, method=None):
        """Call the repository REST API."""
        return self.request(f"repos/{self.repository}/{path}", data, method)

    def read_file(self, branch, path):
        """Read a small file at a specific ref, distinguishing absence from empty content."""
        try:
            result = self.repo(f"contents/{path}?" + urlencode({"ref": branch}))
        except HTTPError as error:
            if error.code == 404:
                return None
            raise
        if result["encoding"] != "base64":
            raise RuntimeError("Unexpected file encoding")
        return base64.b64decode(result["content"]).decode()

    def create_file(self, branch, path, content, message):
        """Create a file without permission to overwrite an existing one."""
        self.repo(f"contents/{path}", {"branch": branch, "message": message,
                                      "content": base64.b64encode(content.encode()).decode()}, "PUT")

    def start_branch(self, branch):
        """Create the work branch from current main, resuming an existing branch if needed."""
        try:
            self.repo(f"git/ref/heads/{branch}")
        except HTTPError as error:
            if error.code != 404:
                raise
            sha = self.repo("git/ref/heads/main")["object"]["sha"]
            self.repo("git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})

    def find_pull(self, branch):
        """Find even a closed draft, so a replay cannot reopen discarded work."""
        owner = self.repository.split("/")[0]
        query = urlencode(dict(state="all", head=f"{owner}:{branch}", base="main"))
        pulls = self.repo(f"pulls?{query}")
        if len(pulls) > 1:
            raise RuntimeError("Multiple pull requests for the work branch")
        return pulls[0] if pulls else None
