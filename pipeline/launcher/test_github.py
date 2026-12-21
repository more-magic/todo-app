"""Check the project API boundary without touching a board."""

import unittest
from unittest.mock import Mock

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

    def test_partial_response_is_not_a_success(self):
        """Handle GraphQL errors even when the response also contains data."""
        self.github.request.return_value = dict(self.board("Coding"), errors=[dict(message="denied")])
        with self.assertRaisesRegex(RuntimeError, "project access"):
            self.github.read_card(7)
