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
                     timelineItems=dict(nodes=events))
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
