"""Check the project API boundary without touching a board."""

import unittest
from unittest.mock import Mock, call
from urllib.error import HTTPError

from github import GitHub


class ProjectTests(unittest.TestCase):
    def setUp(self):
        """Prepare two boards holding the same issue."""
        self.github = GitHub("org/repo", "unused", 2)
        self.github.request = Mock()

    def board(self, status):
        """Return a project query response containing an unrelated item first."""
        field = dict(id="field", options=[dict(name="Coding", id="option")])
        project = dict(id="target", field=field)
        cards = [dict(id="other", project=dict(id="wrong")),
                 dict(id="item", project=project, fieldValueByName=dict(name=status))]
        return dict(data=dict(organization=dict(projectV2=project),
                              repository=dict(issue=dict(projectItems=dict(nodes=cards)))))

    def test_move_the_configured_card(self):
        """Use project item and option IDs and then verify the resulting status."""
        self.github.request.side_effect = [self.board("Ready for coding"), dict(data={}), self.board("Coding")]
        self.github.move_card(7, "Ready for coding", "Coding")
        mutation = self.github.request.call_args_list[1].args[1]["variables"]["input"]
        self.assertEqual(mutation, dict(projectId="target", itemId="item", fieldId="field",
                                        value=dict(singleSelectOptionId="option")))

    def test_changed_card_is_not_moved(self):
        """Stop when a card was withdrawn while a job waited."""
        self.github.request.return_value = self.board("Backlog")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.github.move_card(7, "Ready for coding", "Coding")
        self.github.request.assert_called_once()

    def test_unconfirmed_write_stops_the_run(self):
        """Refuse to start work on a card that did not move."""
        self.github.request.return_value = self.board("Ready for coding")
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.github.move_card(7, "Ready for coding", "Coding")

    def test_missing_column_names_the_target(self):
        """Explain which project and column need attention before any write."""
        self.github.request.return_value = self.board("Backlog")
        with self.assertRaisesRegex(RuntimeError, "Project 2.*Contract"):
            self.github.move_card(7, "Backlog", "Contract")
        self.github.request.assert_called_once()

    def test_move_error_names_the_operation_without_echoing_response_text(self):
        """Distinguish a write permission failure without leaking a GitHub payload."""
        denied = dict(errors=[dict(type="FORBIDDEN", message="private payload")])
        self.github.request.side_effect = [self.board("Ready for coding"), denied]
        with self.assertRaisesRegex(RuntimeError, "move card.*project access") as error:
            self.github.move_card(7, "Ready for coding", "Coding")
        self.assertNotIn("private payload", str(error.exception))

    def test_partial_response_is_not_a_success(self):
        """Handle GraphQL errors even when the response also contains data."""
        self.github.request.return_value = dict(self.board("Coding"), errors=[dict(message="denied")])
        with self.assertRaisesRegex(RuntimeError, "project access"):
            self.github.read_card(7)


class RestTests(unittest.TestCase):
    """Check repository REST operations without contacting GitHub."""

    def setUp(self):
        """Replace the HTTP boundary with a mock."""
        self.github = GitHub("org/repo", "unused", 2)
        self.github.request = Mock()

    def test_read_file_missing_and_denied(self):
        """Only a 404 means the file is absent."""
        self.github.request.side_effect = [
            HTTPError("url", 404, "missing", {}, None),
            HTTPError("url", 403, "denied", {}, None),
        ]
        self.assertIsNone(self.github.read_file("work", "file"))
        with self.assertRaises(HTTPError) as error:
            self.github.read_file("work", "file")
        self.assertEqual(error.exception.code, 403)

    def test_read_file_decodes_content(self):
        """Decode a file from the requested branch."""
        self.github.request.return_value = {"encoding": "base64", "content": "aGVsbG8="}
        self.assertEqual(self.github.read_file("work", "file"), "hello")
        self.github.request.assert_called_once_with("repos/org/repo/contents/file?ref=work", None, None)

    def test_create_file_uses_put_without_sha(self):
        """Create a base64 file on the branch without an overwrite SHA."""
        self.github.create_file("work", "file", "hello", "add file")
        self.github.request.assert_called_once_with(
            "repos/org/repo/contents/file",
            dict(branch="work", message="add file", content="aGVsbG8="), "PUT",
        )

    def test_start_branch_creates_from_main_when_missing(self):
        """Create a missing branch from the current main SHA."""
        self.github.request.side_effect = [
            HTTPError("url", 404, "missing", {}, None), {"object": {"sha": "abc"}}, {},
        ]
        self.github.start_branch("work")
        self.assertEqual(self.github.request.call_args_list, [
            call("repos/org/repo/git/ref/heads/work", None, None),
            call("repos/org/repo/git/ref/heads/main", None, None),
            call("repos/org/repo/git/refs", {"ref": "refs/heads/work", "sha": "abc"}, None),
        ])

    def test_start_branch_reuses_existing_and_propagates_errors(self):
        """Reuse an existing branch and propagate non-404 failures."""
        self.github.request.return_value = {"object": {"sha": "existing"}}
        self.github.start_branch("work")
        self.github.request.assert_called_once()
        self.github.request.side_effect = HTTPError("url", 403, "denied", {}, None)
        with self.assertRaises(HTTPError):
            self.github.start_branch("work")
        self.assertEqual(self.github.request.call_count, 2)

    def test_find_pull_includes_closed_and_rejects_multiple(self):
        """Return a closed pull and reject ambiguous matches."""
        closed = {"number": 7, "state": "closed"}
        self.github.request.side_effect = [[], [closed], [closed, {"number": 8}]]
        self.assertIsNone(self.github.find_pull("work"))
        self.assertEqual(self.github.find_pull("work"), closed)
        with self.assertRaisesRegex(RuntimeError, "Multiple pull"):
            self.github.find_pull("work")
        self.assertEqual(self.github.request.call_args.args[0],
                         "repos/org/repo/pulls?state=all&head=org%3Awork&base=main")

    def test_approval_requires_a_human_move_after_the_last_edit(self):
        """Refuse bots, automation, unrelated boards, stale moves and ambiguous timestamps."""
        status = dict(name="Ready for contract", updatedAt="2026-01-01T10:00:01Z")
        move = dict(__typename="ProjectV2ItemStatusChangedEvent", project=dict(id="board"),
                    status=status["name"], createdAt=status["updatedAt"], wasAutomated=False,
                    actor=dict(__typename="User", login="editor"))
        events = [move]
        issue = dict(state="OPEN", lastEditedAt=None, createdAt="2026-01-01T09:00:00Z",
                     author=dict(__typename="User", login="writer"), timelineItems=dict(nodes=events))
        self.github.request.return_value = dict(role_name="maintain")
        self.github.graphql = Mock(return_value=dict(node=dict(fieldValueByName=status),
                                                     repository=dict(issue=issue)))
        read = self.github.read_approved_issue
        self.assertIs(read(7, "board", "item"), issue)
        for override in [dict(wasAutomated=True), dict(actor=None), dict(actor=dict(__typename="Bot")),
                         dict(project=None), dict(project=dict(id="other")), dict(status="Backlog"),
                         dict(createdAt=issue["createdAt"])]:
            events[0] = {**move, **override}
            with self.assertRaises(RuntimeError):
                read(7, "board", "item")
        events[0] = move
        for edited in (status["updatedAt"], "2026-01-01T10:01:00Z"):
            issue["lastEditedAt"] = edited
            with self.assertRaisesRegex(RuntimeError, "changed"):
                read(7, "board", "item")
        issue["lastEditedAt"] = None
        events.append(dict(__typename="RenamedTitleEvent", createdAt=status["updatedAt"]))
        with self.assertRaisesRegex(RuntimeError, "changed"):
            read(7, "board", "item")


class MaintainerTests(unittest.TestCase):
    """Check who may write and approve an issue without contacting GitHub."""

    def setUp(self):
        """Prepare an approved issue with a separate author and mover."""
        self.github = GitHub("org/repo", "unused", 2)
        status = dict(name="Ready for contract", updatedAt="2026-01-01T10:00:01Z")
        self.move = dict(__typename="ProjectV2ItemStatusChangedEvent", project=dict(id="board"),
                         status=status["name"], createdAt=status["updatedAt"], wasAutomated=False,
                         actor=dict(__typename="User", login="mover"))
        self.issue = dict(state="OPEN", lastEditedAt=None, createdAt="2026-01-01T09:00:00Z",
                          author=dict(__typename="User", login="author"),
                          timelineItems=dict(nodes=[self.move]))
        self.github.graphql = Mock(return_value=dict(node=dict(fieldValueByName=status),
                                                     repository=dict(issue=self.issue)))
        self.roles = dict(author="maintain", mover="admin")
        self.github.request = Mock(side_effect=self.answer_role_request)

    def answer_role_request(self, path, data=None, method=None):
        """Answer like the permission endpoint, including its misleading legacy field."""
        login = path.split("/")[-2]
        if login not in self.roles:
            raise HTTPError("url", 404, "missing", {}, None)
        return dict(permission="write", role_name=self.roles[login])

    def read(self):
        """Read the issue as the launcher does before freezing it."""
        return self.github.read_approved_issue(7, "board", "item")

    def test_query_asks_for_the_author(self):
        """Request the author's type and login together with the issue."""
        self.read()
        self.assertIn("author { __typename login }", self.github.graphql.call_args.args[0])

    def test_maintain_and_admin_are_allowed(self):
        """Accept either role for the author and for the mover."""
        for author_role in ("maintain", "admin"):
            for mover_role in ("maintain", "admin"):
                self.roles.update(author=author_role, mover=mover_role)
                self.assertIs(self.read(), self.issue)

    def test_other_author_roles_are_refused(self):
        """Tell a maintainer to rewrite a report from anyone else."""
        for role in ("write", "triage", "read", "none", "custom"):
            self.roles["author"] = role
            with self.assertRaisesRegex(RuntimeError, "author.*rewrite.*new issue"):
                self.read()

    def test_other_mover_roles_are_refused(self):
        """Name the mover when only the approval fails."""
        for role in ("write", "triage", "read", "none", "custom"):
            self.roles["mover"] = role
            with self.assertRaisesRegex(RuntimeError, "moved the card.*move it back"):
                self.read()

    def test_bot_and_deleted_authors_are_refused(self):
        """Refuse an author who is not a human user, without looking up a role."""
        for author in (dict(__typename="Bot", login="author"),
                       dict(__typename="Organization", login="author"), None):
            self.issue["author"] = author
            with self.assertRaisesRegex(RuntimeError, "author"):
                self.read()
        self.github.request.assert_not_called()

    def test_missing_collaborator_is_refused(self):
        """Treat a 404 as no role for either person."""
        for login, reason in (("author", "author"), ("mover", "moved the card")):
            self.roles = dict(author="admin", mover="admin")
            del self.roles[login]
            with self.assertRaisesRegex(RuntimeError, reason):
                self.read()

    def test_other_lookup_errors_propagate(self):
        """Fail closed when GitHub cannot answer."""
        self.github.request.side_effect = HTTPError("url", 403, "denied", {}, None)
        with self.assertRaises(HTTPError) as error:
            self.read()
        self.assertEqual(error.exception.code, 403)

    def test_same_author_and_mover_are_looked_up_once(self):
        """Avoid a second request for the same login."""
        self.move["actor"]["login"] = "author"
        self.read()
        self.github.request.assert_called_once_with(
            "repos/org/repo/collaborators/author/permission", None, None)

    def test_login_is_quoted_in_the_path(self):
        """Keep an unusual login inside its own path segment."""
        self.issue["author"]["login"] = self.move["actor"]["login"] = "a/b[bot]"
        self.roles["a%2Fb%5Bbot%5D"] = "admin"
        self.read()
        self.github.request.assert_called_once_with(
            "repos/org/repo/collaborators/a%2Fb%5Bbot%5D/permission", None, None)
