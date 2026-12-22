# Comment on the issue with a link to the run when the launcher starts work

### Goal

When the launcher starts working on an issue, it posts a comment on that issue with a link to the GitHub Actions run. The maintainer can then follow the run, and see later what the automation did for the issue.

Today nothing on the issue shows that a run has started. The card moves to Contract, but it stays there both while the agent works and while the contract waits for the maintainer.

Decisions:

- Work starts when the launcher has moved the card to Contract. It posts the comment then, before the agent starts.
- Every run that starts an agent posts its own new comment, so the issue keeps the history.
- The comment says that a run was started, and is not changed afterwards. The link shows the result.
- If the comment cannot be posted, the launcher writes a warning in the run log and continues.

The writer app and the token in `.github/workflows/launcher.yml` can already write to issues. The launcher has no code yet that posts a comment. `pipeline/launcher/README.md` must describe the new comment.

### Out of scope

- Updating the comment with the result of the run.
- Which cards the launcher accepts, and the order in which it takes them.
- The columns of the board, and when a card moves.

### What "done" means

Soon after the maintainer moves a card to "Ready for contract" and the launcher takes it, the issue has a new comment. The link in the comment opens the run that works on the issue.

### Confirmed examples

- When run 51186319053 starts working on issue 30, issue 30 gets a comment that links to https://github.com/more-magic/todo-app/actions/runs/51186319053.
- When the agent fails after the comment was posted, the comment stays as it is, and its link opens the failed run.
- When the maintainer starts a second run for an issue that is already in Contract, and the agent starts again, the issue has two comments, each with the link to its own run.
- When the launcher refuses a card, that issue gets no comment.
- When closing issue A starts a run that takes issue B, issue B gets the comment and issue A does not.
