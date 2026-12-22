"""Check the project API boundary without touching a board."""

import unittest
from unittest.mock import Mock, call
from urllib.error import HTTPError

from github import GitHub, IssueRefused

READY = "Ready for contract"
FIELD = dict(id="field", name="Stage", options=[dict(name="Coding", id="option")])


class CardTests(unittest.TestCase):
    """Check reading and moving a card without contacting GitHub."""

    def setUp(self):
        """Replace the HTTP boundary with a mock."""
        self.github = GitHub("org/repo", "unused", 2, "Stage")
        self.github.request = Mock()

    def card(self, stage):
        """Return an issue response containing an unrelated field first."""
        values = [
            {},
            dict(name="High", field=dict(id="other", name="Priority", options=[])),
            dict(name=stage, field=FIELD),
        ]
        return dict(data=dict(repository=dict(issue=dict(id="issue", issueFieldValues=dict(nodes=values)))))

    def test_move_sets_the_stage_field(self):
        """Use the issue, field and option IDs and then verify the resulting stage."""
        self.github.request.side_effect = [self.card("Ready for coding"), dict(data={}), self.card("Coding")]
        self.github.move_card(7, "Ready for coding", "Coding")
        self.assertEqual(
            self.github.request.call_args_list[1].args[1]["variables"],
            dict(issue="issue", field="field", option="option"),
        )

    def test_changed_card_is_not_moved(self):
        """Stop when a card was withdrawn while a job waited."""
        self.github.request.return_value = self.card("Backlog")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.github.move_card(7, "Ready for coding", "Coding")
        self.github.request.assert_called_once()

    def test_unconfirmed_write_stops_the_run(self):
        """Refuse to start work on a card that did not move."""
        self.github.request.return_value = self.card("Ready for coding")
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.github.move_card(7, "Ready for coding", "Coding")

    def test_missing_option_names_the_target(self):
        """Explain which field and option need attention before any write."""
        self.github.request.return_value = self.card("Backlog")
        with self.assertRaisesRegex(RuntimeError, "Stage.*Contract"):
            self.github.move_card(7, "Backlog", "Contract")
        self.github.request.assert_called_once()

    def test_issue_without_a_stage(self):
        """Report no stage and refuse a move that expects one."""
        self.github.request.return_value = dict(
            data=dict(repository=dict(issue=dict(id="issue", issueFieldValues=dict(nodes=[]))))
        )
        self.assertIsNone(self.github.read_stage(7))
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.github.move_card(7, "Backlog", "Coding")

    def test_first_stage(self):
        """Look up the stage field when the issue has no value to read it from."""
        empty = dict(data=dict(repository=dict(issue=dict(id="issue", issueFieldValues=dict(nodes=[])))))
        stage = dict(id="field", name="Stage", options=[dict(id="option", name="Backlog")])
        for nodes in ([], [{}, None, dict(id="other", name="Priority", options=[])]):
            missing = dict(data=dict(repository=dict(issueFields=dict(nodes=nodes))))
            self.github.request.side_effect = [empty, missing]
            with self.assertRaisesRegex(RuntimeError, "Cannot find the issue field Stage"):
                self.github.move_card(7, None, "Backlog")
        self.github.request.side_effect = [empty, dict(errors=[dict(type="FORBIDDEN")])]
        with self.assertRaisesRegex(RuntimeError, "read stage field.*writer access"):
            self.github.move_card(7, None, "Backlog")
        fields = dict(data=dict(repository=dict(issueFields=dict(nodes=[{}, stage]))))
        self.github.request.side_effect = [empty, fields, dict(data={}), self.card("Backlog")]
        self.github.move_card(7, None, "Backlog")
        self.assertEqual(
            self.github.request.call_args_list[-2].args[1]["variables"],
            dict(issue="issue", field="field", option="option"),
        )

    def test_move_error_names_the_operation_without_echoing_response_text(self):
        """Distinguish a write permission failure without leaking a GitHub payload."""
        denied = dict(errors=[dict(type="FORBIDDEN", message="private payload")])
        self.github.request.side_effect = [self.card("Ready for coding"), denied]
        with self.assertRaisesRegex(RuntimeError, "move card.*writer access") as error:
            self.github.move_card(7, "Ready for coding", "Coding")
        self.assertNotIn("private payload", str(error.exception))

    def test_partial_response_is_not_a_success(self):
        """Handle GraphQL errors even when the response also contains data."""
        self.github.request.return_value = dict(self.card("Coding"), errors=[dict(message="denied")])
        with self.assertRaisesRegex(RuntimeError, "writer access"):
            self.github.read_card(7)


class QueueTests(unittest.TestCase):
    """Check reading the board without contacting GitHub."""

    def setUp(self):
        """Replace the HTTP boundary with a mock."""
        self.github = GitHub("org/repo", "unused", 2, "Stage")

    def item(self, number, blockers=(), **changes):
        """Return one board item holding an issue."""
        issue = dict(
            number=number, state="OPEN", repository=dict(nameWithOwner="org/repo"), blockedBy=dict(nodes=list(blockers))
        )
        return dict(fieldValueByName=dict(issueFieldValue=dict(name=READY)), content={**issue, **changes})

    def page(self, items, cursor=None):
        """Return one page of board items."""
        info = dict(hasNextPage=cursor is not None, endCursor=cursor)
        return dict(organization=dict(projectV2=dict(items=dict(nodes=items, pageInfo=info))))

    def test_order_and_filter_across_pages(self):
        """Keep the board order and leave out pull requests, closed issues and other repositories."""
        self.github.graphql = Mock(
            side_effect=[
                self.page(
                    [
                        self.item(9),
                        dict(fieldValueByName=None, content={}),
                        dict(fieldValueByName=None, content=None),
                        self.item(8, state="CLOSED"),
                    ],
                    "next",
                ),
                self.page(
                    [
                        self.item(7, repository=dict(nameWithOwner="org/other")),
                        {**self.item(3), "fieldValueByName": None},
                    ]
                ),
            ]
        )
        self.assertEqual(
            self.github.read_queue(),
            [dict(number=9, stage=READY, blockers=[]), dict(number=3, stage=None, blockers=[])],
        )
        self.assertEqual([request.args[1]["after"] for request in self.github.graphql.call_args_list], [None, "next"])

    def test_only_completed_blockers_are_finished(self):
        """Keep waiting for open, abandoned and unreadable blockers."""
        blockers = [
            dict(number=1, state="CLOSED", stateReason="COMPLETED"),
            dict(number=2, state="OPEN", stateReason=None),
            dict(number=4, state="CLOSED", stateReason="NOT_PLANNED"),
            None,
        ]
        self.github.graphql = Mock(return_value=self.page([self.item(9, blockers)]))
        unfinished = self.github.read_queue()[0]["blockers"]
        self.assertEqual(len(unfinished), 3)
        self.assertEqual(unfinished[0], "#2")
        self.assertRegex(unfinished[1], "#4.*without being completed")

    def test_missing_project_is_an_error(self):
        """Do not mistake an unreadable board for an empty one."""
        self.github.graphql = Mock(return_value=dict(organization=dict(projectV2=None)))
        with self.assertRaisesRegex(RuntimeError, "project"):
            self.github.read_queue()


class RestTests(unittest.TestCase):
    """Check repository REST operations without contacting GitHub."""

    def setUp(self):
        """Replace the HTTP boundary with a mock."""
        self.github = GitHub("org/repo", "unused", 2, "Stage")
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
            dict(branch="work", message="add file", content="aGVsbG8="),
            "PUT",
        )

    def test_start_branch_creates_from_main_when_missing(self):
        """Create a missing branch from the current main SHA."""
        self.github.request.side_effect = [
            HTTPError("url", 404, "missing", {}, None),
            {"object": {"sha": "abc"}},
            {},
        ]
        self.github.start_branch("work")
        self.assertEqual(
            self.github.request.call_args_list,
            [
                call("repos/org/repo/git/ref/heads/work", None, None),
                call("repos/org/repo/git/ref/heads/main", None, None),
                call("repos/org/repo/git/refs", {"ref": "refs/heads/work", "sha": "abc"}, None),
            ],
        )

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
        self.assertEqual(
            self.github.request.call_args.args[0], "repos/org/repo/pulls?state=all&head=org%3Awork&base=main"
        )


class MaintainerTests(unittest.TestCase):
    """Check who may write and approve an issue without contacting GitHub."""

    def setUp(self):
        """Prepare an approved issue with a separate author and mover."""
        self.github = GitHub("org/repo", "unused", 2, "Stage")
        self.move = dict(
            __typename="IssueFieldChangedEvent",
            issueField=dict(id="field"),
            stage=READY,
            createdAt="2026-01-01T10:00:01Z",
            actor=dict(__typename="User", login="mover"),
        )
        self.events = [self.move]
        self.issue = dict(
            state="OPEN",
            lastEditedAt=None,
            createdAt="2026-01-01T09:00:00Z",
            author=dict(__typename="User", login="author"),
            timelineItems=dict(nodes=self.events),
        )
        self.github.read_card = Mock(return_value=(READY, "issue", FIELD))
        self.github.graphql = Mock(return_value=dict(repository=dict(issue=self.issue)))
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
        return self.github.read_approved_issue(7, READY)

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
        for author in (dict(__typename="Bot", login="author"), dict(__typename="Organization", login="author"), None):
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
        self.github.request.assert_called_once_with("repos/org/repo/collaborators/author/permission", None, None)

    def test_login_is_quoted_in_the_path(self):
        """Keep an unusual login inside its own path segment."""
        self.issue["author"]["login"] = self.move["actor"]["login"] = "a/b[bot]"
        self.roles["a%2Fb%5Bbot%5D"] = "admin"
        self.read()
        self.github.request.assert_called_once_with(
            "repos/org/repo/collaborators/a%2Fb%5Bbot%5D/permission", None, None
        )

    def test_only_a_human_move_into_the_stage_is_an_approval(self):
        """Refuse bots, unknown people, other fields, other stages and a cleared field."""
        for change in (
            dict(actor=None),
            dict(actor=dict(__typename="Bot", login="writer")),
            dict(issueField=dict(id="other")),
            dict(issueField=None),
            dict(stage="Backlog"),
        ):
            self.events[0] = {**self.move, **change}
            with self.assertRaisesRegex(IssueRefused, "human move"):
                self.read()
        removed = dict(
            __typename="IssueFieldRemovedEvent",
            issueField=dict(id="field"),
            createdAt="2026-01-01T10:00:02Z",
            actor=self.move["actor"],
        )
        self.events[:] = [self.move, removed]
        with self.assertRaisesRegex(IssueRefused, "human move"):
            self.read()

    def test_the_last_move_counts(self):
        """Do not accept an earlier approval after a bot moved the card again."""
        self.events.append({**self.move, "actor": dict(__typename="Bot", login="writer")})
        with self.assertRaisesRegex(IssueRefused, "human move"):
            self.read()

    def test_edits_after_or_during_the_move_are_refused(self):
        """Require the approved text to be older than the move."""
        for edited in (self.move["createdAt"], "2026-01-01T10:01:00Z"):
            self.issue["lastEditedAt"] = edited
            with self.assertRaisesRegex(IssueRefused, "changed"):
                self.read()
        self.issue["lastEditedAt"] = None
        self.events.append(dict(__typename="RenamedTitleEvent", createdAt=self.move["createdAt"]))
        with self.assertRaisesRegex(IssueRefused, "changed"):
            self.read()

    def test_closed_or_moved_issue_is_refused(self):
        """Stop when the issue left the ready stage before the job started."""
        self.issue["state"] = "CLOSED"
        with self.assertRaisesRegex(IssueRefused, "no longer"):
            self.read()
        self.issue["state"] = "OPEN"
        self.github.read_card.return_value = (None, "issue", None)
        with self.assertRaisesRegex(IssueRefused, "no longer"):
            self.read()
