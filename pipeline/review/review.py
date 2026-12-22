"""Prepare the input for Claude's pull request review and publish the result.

`prepare` saves the change as files, so Claude needs no access to GitHub.
`publish` posts Claude's structured result as a review on the pull request.
It fails if there is no result or if Claude did not read every changed file,
so a green check always means that a complete review was posted.

Environment: GH_TOKEN, GITHUB_REPOSITORY, PR_NUMBER, BASE_SHA, HEAD_SHA. `publish` also
needs RESULT, the JSON described in schema.json, and RUN_URL.
"""

import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

INPUT = Path(".review")
MAX_FILES = 300  # GitHub lists no more files than this for one comparison
HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class IncompleteReview(Exception):
    """Claude did not deliver a complete review."""


def main():
    """Run the step named on the command line."""
    steps = {"prepare": prepare_review_input, "publish": publish_review}
    try:
        steps[sys.argv[1]]()
    except IncompleteReview as problem:
        sys.exit(f"::error::{problem}")


def request_github(path, data=None, accept="application/vnd.github+json"):
    """Call the repository's REST API and return the response text."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    headers = {"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": accept}
    payload = None if data is None else json.dumps(data).encode()
    with urlopen(Request(url, payload, headers), timeout=60) as response:
        return response.read().decode(errors="replace")


def compare_reviewed_commits(accept="application/vnd.github+json"):
    """Return the change up to the reviewed commit, unaffected by later pushes."""
    return request_github(f"compare/{os.environ['BASE_SHA']}...{os.environ['HEAD_SHA']}", accept=accept)


def list_changed_files():
    """Return GitHub's records of the files changed up to the reviewed commit."""
    files = json.loads(compare_reviewed_commits())["files"]
    if len(files) >= MAX_FILES:
        raise IncompleteReview(f"The change has {MAX_FILES} or more files, too many to review completely")
    return files


def prepare_review_input():
    """Save the description, the list of files and the diff of the exact reviewed commit."""
    pull = json.loads(request_github(f"pulls/{os.environ['PR_NUMBER']}"))
    INPUT.mkdir()
    (INPUT / "pull_request.md").write_text(f"# {pull['title']}\n\n{pull['body'] or ''}\n", encoding="utf-8")
    (INPUT / "files.txt").write_text(
        "".join(f"{file['filename']}\n" for file in list_changed_files()), encoding="utf-8"
    )
    (INPUT / "change.diff").write_text(compare_reviewed_commits("application/vnd.github.diff"), encoding="utf-8")


def publish_review():
    """Post the findings, then fail if part of the change was not reviewed."""
    if not os.environ["RESULT"]:
        raise IncompleteReview("Claude returned no review")
    result = json.loads(os.environ["RESULT"])
    files = list_changed_files()
    unread = sorted({file["filename"] for file in files} - set(result["files_read"]))
    request_github(f"pulls/{os.environ['PR_NUMBER']}/reviews", compose_review(result, files, unread))
    if unread:
        raise IncompleteReview("Claude did not read: " + ", ".join(unread))


def compose_review(result, files, unread):
    """Build the review, with a comment on each line that GitHub can show one on."""
    lines = {file["filename"]: list_commentable_lines(file.get("patch", "")) for file in files}
    comments, general = [], []
    for finding in result["findings"]:
        text = f"**{finding['title']}**\n\n{finding['explanation']}"
        if finding["line"] in lines.get(finding["path"], ()):
            comments.append(dict(path=finding["path"], line=finding["line"], side="RIGHT", body=text))
        else:
            general.append(
                f"{text}\n\nIn `{finding['path']}`" + (f", line {finding['line']}" if finding["line"] else "")
            )
    count = len(result["findings"])
    outcome = {0: "No problems found.", 1: "1 problem found."}.get(count, f"{count} problems found.")
    parts = [f"## Claude review\n\n**{outcome}** {result['summary']}"]
    if unread:
        parts.append("**This review is incomplete.** Not read:\n" + "\n".join(f"- `{path}`" for path in unread))
    parts.extend(general)
    parts.append(f"Read {len(files) - len(unread)} of {len(files)} changed files. [Run]({os.environ['RUN_URL']})")
    return dict(commit_id=os.environ["HEAD_SHA"], event="COMMENT", body="\n\n".join(parts), comments=comments)


def list_commentable_lines(patch):
    """Return the new line numbers shown in a file's diff."""
    lines, number = set(), 0
    for line in patch.splitlines():
        hunk = HUNK.match(line)
        if hunk:
            number = int(hunk[1])
        elif line.startswith(("+", " ")):
            lines.add(number)
            number += 1
    return lines


if __name__ == "__main__":
    main()
