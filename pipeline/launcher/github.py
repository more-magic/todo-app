"""GitHub operations for a single supervised launcher run."""

import base64
import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

MAINTAINER_ROLES = ("maintain", "admin")

STAGE_VALUE = """
... on IssueFieldSingleSelectValue {
  name field { ... on IssueFieldSingleSelect { id name options { id name } } }
}
"""

CARD = (
    """
query($owner:String!, $repo:String!, $issue:Int!) {
  repository(owner:$owner, name:$repo) {
    issue(number:$issue) {
      id issueFieldValues(first:100) { nodes { %s } }
    }
  }
}
"""
    % STAGE_VALUE
)

QUEUE = (
    """
query($owner:String!, $project:Int!, $field:String!, $after:String) {
  organization(login:$owner) {
    projectV2(number:$project) {
      items(first:100, after:$after, orderBy:{field:POSITION, direction:ASC}) {
        pageInfo { hasNextPage endCursor }
        nodes {
          fieldValueByName(name:$field) {
            ... on ProjectV2ItemIssueFieldValue { issueFieldValue { %s } }
          }
          content {
            ... on Issue {
              number state repository { nameWithOwner }
              blockedBy(first:100) { nodes { number state stateReason } }
            }
          }
        }
      }
    }
  }
}
"""
    % STAGE_VALUE
)

APPROVAL = """
query($owner:String!, $repo:String!, $issue:Int!) {
  repository(owner:$owner, name:$repo) {
    issue(number:$issue) {
      number title body state lastEditedAt createdAt
      author { __typename login }
      timelineItems(last:100, itemTypes:[ISSUE_FIELD_ADDED_EVENT, ISSUE_FIELD_CHANGED_EVENT,
                                         ISSUE_FIELD_REMOVED_EVENT, RENAMED_TITLE_EVENT]) {
        nodes {
          __typename
          ... on IssueFieldAddedEvent {
            createdAt actor { __typename login } stage: value
            issueField { ... on IssueFieldSingleSelect { id } }
          }
          ... on IssueFieldChangedEvent {
            createdAt actor { __typename login } stage: newValue
            issueField { ... on IssueFieldSingleSelect { id } }
          }
          ... on IssueFieldRemovedEvent {
            createdAt actor { __typename login }
            issueField { ... on IssueFieldSingleSelect { id } }
          }
          ... on RenamedTitleEvent { createdAt }
        }
      }
    }
  }
}
"""

STAGE_FIELDS = """
query($owner:String!, $repo:String!) {
  repository(owner:$owner, name:$repo) {
    issueFields(first:100) { nodes { ... on IssueFieldSingleSelect { id name options { id name } } } }
  }
}
"""

MOVE = """
mutation($issue:ID!, $field:ID!, $option:ID!) {
  setIssueFieldValue(input:{issueId:$issue, issueFields:[{fieldId:$field, singleSelectOptionId:$option}]}) {
    issue { id }
  }
}
"""


class IssueRefused(RuntimeError):
    """The issue needs a maintainer's attention before an agent may start on it."""


class GitHub:
    """Use the writer identity only on the host."""

    def __init__(self, repository, token, project, stage_field):
        """Bind requests to one repository, organization project and issue field for the stage."""
        self.repository = repository
        self.token = token
        self.project = project
        self.stage_field = stage_field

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
            operation = {MOVE: "move card", QUEUE: "read queue", STAGE_FIELDS: "read stage field"}.get(
                query, "read card"
            )
            error_type = result["errors"][0].get("type")
            hint = {
                "FORBIDDEN": "check writer access to issues and projects",
                "NOT_FOUND": "check the project number and issue visibility",
                "RATE_LIMITED": "retry when the API rate limit resets",
            }.get(error_type, "check writer access and the stage field")
            raise RuntimeError(f"Cannot {operation} for project {self.project}: {hint}")
        return result["data"]

    def read_approved_issue(self, number, ready_stage):
        """Read the issue and verify that a maintainer moved its current text into the ready stage."""
        stage, _, field = self.read_card(number)
        owner, repo = self.repository.split("/")
        issue = self.graphql(APPROVAL, dict(owner=owner, repo=repo, issue=number))["repository"]["issue"]
        if issue["state"] != "OPEN" or stage != ready_stage or field is None:
            raise IssueRefused(f"Issue is no longer open in {ready_stage}")
        events = [event for event in issue["timelineItems"]["nodes"] if event]
        moves = [event for event in events if (event.get("issueField") or {}).get("id") == field["id"]]
        move = moves[-1] if moves else {}
        if move.get("stage") != ready_stage or (move["actor"] or {}).get("__typename") != "User":
            raise IssueRefused(f"Cannot verify a human move into {ready_stage}")
        edits = [issue["lastEditedAt"] or issue["createdAt"]]
        edits.extend(event["createdAt"] for event in events if event["__typename"] == "RenamedTitleEvent")
        if max(edits) >= move["createdAt"]:
            raise IssueRefused(f"Issue changed since approval. Review it and move it back into {ready_stage}.")
        self.require_maintainer_author_and_mover(issue["author"], move["actor"])
        return issue

    def require_maintainer_author_and_mover(self, author, mover):
        """Refuse unless the human author and the human mover are both maintainers or admins."""
        # The caller has already verified that the mover is a human user.
        if not author or author["__typename"] != "User" or not self.has_maintainer_role(author["login"]):
            raise IssueRefused(
                "The issue author is not a human user with the maintain or admin role. "
                "A maintainer should rewrite the report as a new issue."
            )
        if mover["login"] != author["login"] and not self.has_maintainer_role(mover["login"]):
            raise IssueRefused(
                "The person who moved the card does not have the maintain or admin role. "
                "A maintainer should review the issue, move the card out "
                "and move it back."
            )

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
        """Read the issue's stage, node ID and the definition of the stage field, or None without a stage."""
        owner, repo = self.repository.split("/")
        issue = (self.graphql(CARD, dict(owner=owner, repo=repo, issue=number))["repository"] or {}).get("issue")
        if not issue:
            raise RuntimeError(f"Cannot read issue #{number} in {self.repository}")
        for value in issue["issueFieldValues"]["nodes"]:
            if value and value.get("field", {}).get("name") == self.stage_field:
                return value["name"], issue["id"], value["field"]
        return None, issue["id"], None

    def read_stage(self, number):
        """Read only the issue's current stage."""
        return self.read_card(number)[0]

    def read_queue(self):
        """List this repository's open issues on the board, from top to bottom."""
        owner = self.repository.split("/")[0]
        cards, after = [], None
        while True:
            variables = dict(owner=owner, project=self.project, field=self.stage_field, after=after)
            project = (self.graphql(QUEUE, variables)["organization"] or {}).get("projectV2")
            if not project:
                raise RuntimeError("Cannot read the configured organization project")
            for item in project["items"]["nodes"]:
                issue = item["content"] or {}
                if issue.get("state") == "OPEN" and issue["repository"]["nameWithOwner"] == self.repository:
                    value = (item["fieldValueByName"] or {}).get("issueFieldValue") or {}
                    cards.append(
                        dict(number=issue["number"], stage=value.get("name"), blockers=list_unfinished_blockers(issue))
                    )
            page = project["items"]["pageInfo"]
            if not page["hasNextPage"]:
                return cards
            after = page["endCursor"]

    def read_stage_field(self):
        """Read the definition of the stage field, for an issue that has no stage yet."""
        owner, repo = self.repository.split("/")
        repository = self.graphql(STAGE_FIELDS, dict(owner=owner, repo=repo))["repository"] or {}
        for field in (repository.get("issueFields") or {}).get("nodes", []):
            if field and field.get("name") == self.stage_field:
                return field
        raise RuntimeError(f"Cannot find the issue field {self.stage_field}")

    def move_card(self, number, expected, target):
        """Recheck the stage before writing and verify the move before doing more work."""
        current, issue_id, field = self.read_card(number)
        if current != expected:
            raise RuntimeError("Card changed before the move")
        field = field or self.read_stage_field()
        options = {option["name"]: option["id"] for option in field["options"]}
        if target not in options:
            raise RuntimeError(f"Issue field {self.stage_field} has no option named {target!r}")
        self.graphql(MOVE, dict(issue=issue_id, field=field["id"], option=options[target]))
        if self.read_stage(number) != target:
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
        self.repo(
            f"contents/{path}",
            {"branch": branch, "message": message, "content": base64.b64encode(content.encode()).decode()},
            "PUT",
        )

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
        """Find even a closed pull request, so a replay cannot reopen discarded work."""
        owner = self.repository.split("/")[0]
        query = urlencode(dict(state="all", head=f"{owner}:{branch}", base="main"))
        pulls = self.repo(f"pulls?{query}")
        if len(pulls) > 1:
            raise RuntimeError("Multiple pull requests for the work branch")
        return pulls[0] if pulls else None


def list_unfinished_blockers(issue):
    """Describe the blocking issues that are not closed as completed."""
    blockers = []
    for blocker in issue["blockedBy"]["nodes"]:
        if not blocker:
            blockers.append("an issue the launcher cannot read")
        elif blocker["state"] == "OPEN":
            blockers.append(f"#{blocker['number']}")
        elif blocker["stateReason"] != "COMPLETED":
            blockers.append(
                f"#{blocker['number']}, which was closed without being completed. "
                "Check whether this issue still makes sense, then remove the dependency"
            )
    return blockers
