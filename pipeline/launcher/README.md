# Rehearse the supervised launcher

This draft exercises a real board move, branch and draft pull request with a local
stand-in for the contract author or planner. It uses no model or Docker image.
The output is a receipt for the rehearsal. **Close the demo PR without merging.**
The merge transition is tested with an in-memory project.

## How a run starts

GitHub assigns a runner to one of three jobs in the same workflow. Each job
checks out the pipeline from main, signs in as the writer and runs
`python3 pipeline/launcher/launch.py` with a fixed scenario.

| Job | Example arguments | What the launcher checks |
| --- | --- | --- |
| Start a ready issue | `start --issue 7` | Maintainer, label and current ready column. A status change also supplies `--expected-column` to catch stale events. |
| Advance a merged contract | `contract-merged --pr 10` | Live PR, writer, branch, board state and merged intent before planning. |
| Start or resume manually | `resume --issue 7` | Same issue checks, with permission to continue an active stage from its saved files. |

The workflow selects the scenario. Python selects the role. The launcher
uses the writer token for GitHub operations and keeps it out of the simulator.
The simulator receives the frozen intent and role file in a temporary directory.
It has no working copy of the app. A real coding run will need one inside
Docker Sandbox.

## Run one rehearsal

1. After the workflow is on main, configure the separate writer federation policy
   printed by `pipeline/setup/register_apps.py`. Keep the existing manual PR
   policy until the launcher can replace it. The writer environment is restricted
   to main. The job checks out main with credentials disabled.
2. Create the `launcher-demo` label if needed. As the configured maintainer,
   file a disposable Change issue with all four answers. Use public test text
   only. The title and body are committed to the demo branch.
3. Move the card to **Ready for contract** or, for a separate short-path test,
   **Ready for coding**. Apply the label to start. For an already labeled issue,
   run **supervised launcher** manually from main with the issue number.
4. Check the card moved to **Contract** or **Coding**, the draft belongs to the
   writer, and its branch contains the original intent and a rehearsal receipt.
   Dispatch again to verify there is still only one draft. Close the draft,
   delete the disposable branch and close the test issue when finished.

A board move alone can wake the workflow only when GitHub syncs the column
to a matching issue status. This repo currently lacks both matching statuses.
The workflow filters the rehearsal label before assigning a runner. Keep that
filter in sync with `pipeline.toml` if changing the label.

## What survives a run

GitHub serializes agent jobs and queues up to 100 pending jobs. Each job
rereads the issue and card. A maintainer can dispatch again after a missed
event. No schedule polls an idle board.

An incomplete form returns to **Backlog** before the launcher starts the
simulation. Correct the missing answer, move the issue back to a ready column
and dispatch manually. The snapshot preserves Markdown inside answers and
uses LF line endings. Headings that match form fields are reserved.

The branch name identifies the issue and stage. The first file freezes the intent.
A failed command records its outcome and earliest retry time on the branch.
Each role has its own retry budget. A successful exit with no readable,
nonempty UTF-8 result also counts as a failure.
Dispatch manually after the delay to retry within the configured cap. There is
no automatic retry timer yet. A saved result lets a later dispatch open the PR
without rerunning the command. An existing PR, even a closed one, stops replay.
Use a new issue for a new rehearsal.

An eligible contract merge is checked against the writer, branch, PR number,
merge state and intent on main. The same run advances the card and starts the
planner rehearsal. Keep this transition in the local tests during rehearsal.

## Remaining work for the supervised loop

- Mark exhausted cards for the maintainer. Today the job fails and the
  failure record stays on the branch.
- Enforce the separate two-card limit in **Coding** and select the next
  eligible card when capacity returns. The current queue serializes the
  entire job, including board operations, in GitHub's queue order.
- Verify the merged contract on coding pickup except for a confirmed
  trivial change. The rehearsal accepts a directly queued test issue.
- Decide how to wake delayed retries without keeping a runner occupied.

## Before running a model

The subprocess wrapper is **not a sandbox**. It runs only the checked-in
simulator. Do not substitute an agent command. A real run needs a fresh Docker
Sandbox, the subscription mixin, locked inputs, scanning before publication,
and separate credentials for publishing. The simulation discards command
output. A live harness needs a private output file and a scan before sharing
any transcript. The current snapshot commit and
failure files are rehearsal bookkeeping, not the final implementation PR layout.

The role files in `pipeline/roles/` are placeholders. The simulator only
checks that each file is nonempty. Project model choices live in
`pipeline.toml`. Implementation waits for a judge decision on the plan commit.
A future advisory reviewer should run in a fresh session after checks pass,
read the exact commit and project guidelines, and return findings for the judge
to publish. Neither implementation nor reviewer runs are enabled in this draft.

Run locally with `python3 -m unittest discover pipeline/launcher`.
