"""Check the review's input and publication without contacting GitHub."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import review

PATCH = (
    "@@ -1,3 +1,3 @@ def example():\n first\n-old\n+new\n third\n"
    "@@ -20 +20,2 @@\n twenty\n+added\n\\ No newline at end of file"
)
FILES = [dict(filename="a.py", patch=PATCH), dict(filename="image.png")]
ENV = dict(
    GH_TOKEN="test",
    GITHUB_REPOSITORY="org/repo",
    PR_NUMBER="7",
    BASE_SHA="base",
    HEAD_SHA="head",
    RUN_URL="https://example.com/run",
    RESULT="",
)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        """Replace GitHub with fixed answers and record what would be posted."""
        self.posted = []
        self.files = FILES
        for replacement in (patch.dict(os.environ, ENV), patch.object(review, "request_github", self.answer)):
            replacement.start()
            self.addCleanup(replacement.stop)

    def answer(self, path, data=None, accept=None):
        """Answer the requests of both steps."""
        if data is not None:
            self.posted.append((path, data))
            return "{}"
        if path == "compare/base...head":
            return "the diff" if accept.endswith("diff") else json.dumps(dict(files=self.files))
        # Any other request, such as the pull request's latest file list, could change during the review.
        self.assertEqual(path, "pulls/7")
        return json.dumps(dict(title="Title", body=None))

    def publish(self, findings=(), files_read=("a.py", "image.png")):
        """Publish one result and return the posted review."""
        os.environ["RESULT"] = json.dumps(dict(summary="Checked it.", files_read=files_read, findings=list(findings)))
        review.publish_review()
        return self.posted[0][1]

    def finding(self, **changes):
        """Return a finding on a changed line."""
        return {**dict(path="a.py", line=2, title="Wrong", explanation="It fails."), **changes}

    def test_prepare_saves_the_exact_change(self):
        """Save the text, the file list and the diff of the reviewed commit."""
        with tempfile.TemporaryDirectory() as folder, patch.object(review, "INPUT", Path(folder) / "input"):
            review.prepare_review_input()
            self.assertEqual((review.INPUT / "pull_request.md").read_text(), "# Title\n\n\n")
            self.assertEqual((review.INPUT / "files.txt").read_text(), "a.py\nimage.png\n")
            self.assertEqual((review.INPUT / "change.diff").read_text(), "the diff")

    def test_missing_result_fails(self):
        """Never pass without a review."""
        with self.assertRaisesRegex(review.IncompleteReview, "no review"):
            review.publish_review()
        self.assertFalse(self.posted)

    def test_too_many_files_fail(self):
        """Do not mistake GitHub's shortened file list for the whole change."""
        self.files = [dict(filename=f"{number}.py") for number in range(review.MAX_FILES)]
        with self.assertRaisesRegex(review.IncompleteReview, "too many"):
            self.publish()
        self.assertFalse(self.posted)

    def test_clean_review_is_posted(self):
        """Say on the pull request that nothing was found."""
        posted = self.publish()
        self.assertEqual(self.posted[0][0], "pulls/7/reviews")
        self.assertEqual((posted["commit_id"], posted["event"], posted["comments"]), ("head", "COMMENT", []))
        self.assertIn("No problems found.", posted["body"])
        self.assertIn("Read 2 of 2 changed files", posted["body"])

    def test_unread_file_is_posted_and_fails(self):
        """Keep the findings of an incomplete review, but do not pass."""
        with self.assertRaisesRegex(review.IncompleteReview, "image.png"):
            self.publish([self.finding()], files_read=["a.py", "unknown.py"])
        self.assertIn("incomplete", self.posted[0][1]["body"])
        self.assertEqual(len(self.posted[0][1]["comments"]), 1)

    def test_findings_outside_the_diff_stay_in_the_review_text(self):
        """Avoid line comments that GitHub would reject."""
        outside = [
            self.finding(line=0),
            self.finding(line=10),
            self.finding(path="other.py"),
            self.finding(path="image.png"),
        ]
        posted = self.publish([self.finding(), *outside])
        self.assertEqual(posted["comments"], [dict(path="a.py", line=2, side="RIGHT", body="**Wrong**\n\nIt fails.")])
        self.assertEqual(posted["body"].count("**Wrong**"), 4)
        self.assertIn("5 problems found.", posted["body"])

    def test_commentable_lines(self):
        """Count context and added lines across hunks."""
        self.assertEqual(review.list_commentable_lines(PATCH), {1, 2, 3, 20, 21})
        self.assertEqual(review.list_commentable_lines(""), set())
