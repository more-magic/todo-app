# Supervised launcher

Move an open Change or Bug to **Ready for contract** on the configured project.
The move starts the launcher. Nothing polls the board.
A maintainer must write the issue and a maintainer must move the card.
Both must be human users with the maintain or admin role on the repository.

To use an outsider's report, a maintainer rewrites it as a new issue.
Close the original with a comment that points to the new issue.
Do not link back to the original in the new issue's body.

The launcher refuses an issue with any of these in its title or body:

- HTML comments.
- Link reference definitions, such as `[label]: address`. Use inline links.
- Invisible or control characters.
- Images, including `img`, `picture`, `svg` and `video` tags. Describe them in words.

This is a plain text check, so it also applies inside code blocks.
Inline links and `<details>` sections are allowed.

## Stage field

The board's columns come from the organization issue field **Stage**, not from the
project's own Status field. GitHub Actions starts a workflow when an issue field
changes, but not when a project field changes. The field needs the options Backlog,
Ready for contract, Contract, Ready for coding, Coding and Done. Its name is set in
`pipeline.toml` and repeated in the workflow filter.

A new issue gets the stage **Backlog** automatically, because GitHub cannot give the field
a default value. The project's own Status field is not used.

## Queue

The launcher starts when a card enters **Ready for contract**, when an issue is closed
and when an agent run has finished while another card is ready. One agent runs at a time.

It takes the topmost card that is approved and not blocked. Drag cards to set the order.
Mark dependencies with GitHub's "blocked by" relationship. A blocked card stays in its
column until its blocker is closed as completed. If the blocker was closed for another
reason, the run log asks you to check the dependency.

If your own move is refused, that run fails and gives the reason. Other refused cards
are skipped with a warning. A failed agent run does not start the next card.
Closing an issue moves its card to **Done**.

## Approval

The launcher checks the latest change of the Stage field for a human move.
It rejects later edits and edits in the same second as the move. Review the issue and
move it out and back to approve a new version before the first snapshot.

You can also run **supervised launcher** manually on main. Leave the issue empty to take
the next card. Give an issue number to start that approved issue out of order, even if it
is blocked. Only the configured maintainer can resume an issue that is already in **Contract**.

The launcher writes the approved title and body to `changes/<issue>/intent.md`,
without spaces at the ends of lines, on `agent/intent-<issue>` before claiming the card.
A retry in **Contract** requires the same frozen text. A different saved snapshot requires maintainer review.
An existing rehearsal card needs a fresh move into **Ready for contract**.

Just before an agent starts, the launcher comments on the issue with a link to the run.
Each run that starts an agent adds its own comment, and the launcher never changes it later.
If the comment cannot be posted, the run log has a warning and the work continues.

The contract author decides whether the change needs a contract, and in which component of the
application it belongs. `app_folder` in `pipeline.toml` names the application's folder. The
launcher accepts only `<app_folder>/contract` and `<app_folder>/<component>/contract`.
A change that does not alter what the application does, such as one to the pipeline, needs no
contract. The launcher then gives the reason on the issue and moves the card to
**Ready for coding**. The approved text stays on `agent/intent-<issue>`.

Merging a contract starts a new launcher run on main, because the writer environment
allows only main. That run verifies the merge and advances the card to **Ready for coding**.
The planner is disabled.

For the first trial use a public repository and a disposable Ubuntu runner
with KVM. The sandbox policy allows outbound GET requests, so do not use
this configuration on private code. The writer environment must allow only
main and the launcher must have its own federation policy.
That policy must allow the trigger events `issues` and `workflow_dispatch`.
If you set it up before board moves started the launcher, add `issues` in the writer
app's settings. Without it, the run cannot sign in when a card moves or an issue closes.

In the **writer** environment set the variable `DOCKER_USERNAME` and the
secrets `DOCKER_TOKEN` (Docker personal access token for sandbox login)
and `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`). A secret in
the review environment is unavailable to this workflow.

Review the pull request from `agent/contract-<issue>`. It opens ready for review, because
the agent has finished. GitHub requests a review from the owner of the contract
folder in `CODEOWNERS`. The host checks syntax and scans for secrets. It never executes generated tests.

The sandbox receives a disposable copy of tracked files without Git metadata.
Claude Code uses read-only tools. The kit supplies a placeholder in the VM,
and the sandbox proxy supplies the subscription token. Only the writer on
the host publishes. The real run uses the model and timeout under
`[roles.contract_author]`. It makes one attempt per start. Repeating after
publication reuses the saved branch. Repeating before publication can spend
another model call. No transcript is uploaded.

Run local tests with `python3 -m unittest discover pipeline/launcher`.
The sandbox driver test substitutes a local command for Docker Sandbox.
