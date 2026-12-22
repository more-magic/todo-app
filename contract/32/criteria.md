# Acceptance contract: comment with a run link when the launcher starts work

1. When `run_live_role` starts the contract author for a card in **Ready for contract**, the issue gets a new comment. The comment contains the link `<server>/<repository>/actions/runs/<run id>`, built from `GITHUB_SERVER_URL`, `GITHUB_REPOSITORY` and `GITHUB_RUN_ID`. For run 51186319053 on issue 30 of `more-magic/todo-app`, that link is `https://github.com/more-magic/todo-app/actions/runs/51186319053`. The comment is posted on the issue being worked on.
2. The launcher posts the comment after the card has moved to **Contract** and before the agent starts. Posting the comment is a separate write from moving the card and from starting the agent.
3. Every run that starts an agent posts its own new comment. That includes a maintainer resume of an issue that is already in **Contract**. Two runs on one issue give two comments. Each comment has the link to its own run only.
4. The comment says that a run was started. The launcher never edits or deletes it. If the agent fails afterwards, the one comment stays unchanged, the failure still surfaces, and no update or delete call is made.
5. If the comment cannot be posted, the launcher writes a `::warning::` line in the run log and continues. The agent still starts and the run result is the agent's result.
6. A card the launcher refuses gets no comment. This covers an approved issue that fails validation or the approval checks. It also covers a resume attempt by someone other than the configured maintainer.
7. When closing issue A starts a run that takes issue B, issue B gets the comment and issue A does not. The `issue-closed` scenario posts no comment.
8. `pipeline/launcher/README.md` describes the new comment. It says that the launcher comments with a link to the run when it starts work, that each run adds a new comment, and that a failure to post is only a warning.

## Assumptions

- The run link is built from the standard Actions environment variables. These are already set on the runner, so no workflow change is needed. The writer token already has `permission-issues: write`.
- "Starts an agent" means the point just before `create_draft_contract_pull_request` runs the contract author. The tests replace that function with a stub.
- The tests stand in for the GitHub client with a recording fake. Any method or REST path the implementation uses to post is accepted, as long as the call name or path contains "comment". For example, `repo("issues/N/comments", ..., "POST")` works.
- The existing check that a card is in Ready for contract or Contract stays as it is.

## Open questions

- When a repeated run finds that a contract pull request already exists and no agent starts, should it post a comment? The intent says every run that starts an agent. This contract does not require a comment in that case and does not forbid one.
- Should the link include the run attempt number when a run is re-run? This contract uses the run id only, as in the confirmed example.
- What exact words should the comment use? The tests require only that it mentions a started run and has the link.
