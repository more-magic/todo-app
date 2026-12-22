# Supervised launcher

Move an open Change or Bug to **Ready for contract** on the configured project.
Anyone who can edit the board can approve issue text, including an outside submission.
The launcher checks the latest visible status event for a human move on that project.
It rejects later edits and edits in the same second as the move. Review the issue and
move it out and back to approve a new version before the first snapshot.

Run **supervised launcher** manually on main as the configured maintainer.
Choose **contract_author** and supply the issue number. No label is needed.
A board move alone does not dispatch the workflow yet.

The launcher writes the approved title and body to `changes/<issue>/intent.md`
on `agent/intent-<issue>` before claiming the card. A retry in **Contract** requires
the same frozen text. A different saved snapshot requires maintainer review.
An existing rehearsal card needs a fresh move into **Ready for contract**.
A verified contract merge advances the card to **Ready for coding**. The planner is disabled.

For the first trial use a public repository and a disposable Ubuntu runner
with KVM. The sandbox policy allows outbound GET requests, so do not use
this configuration on private code. The writer environment must allow only
main and the launcher must have its own federation policy.

In the **writer** environment set the variable `DOCKER_USERNAME` and the
secrets `DOCKER_TOKEN` (Docker personal access token for sandbox login)
and `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`). A secret in
the review environment is unavailable to this workflow.

Review the draft on `agent/contract-<issue>`. The host checks syntax and scans
for secrets. It never executes generated tests.

The sandbox receives a disposable copy of tracked files without Git metadata.
Claude Code uses read-only tools. The kit supplies a placeholder in the VM,
and the sandbox proxy supplies the subscription token. Only the writer on
the host publishes. The real run uses the model and timeout under
`[roles.contract_author]`. It makes one attempt per manual dispatch. Repeating after
publication reuses the saved branch. Repeating before publication can spend
another model call. No transcript is uploaded.

Run local tests with `python3 -m unittest discover pipeline/launcher`.
The sandbox driver test substitutes a local command for Docker Sandbox.
