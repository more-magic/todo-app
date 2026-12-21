# Rehearse the supervised launcher

This draft exercises a real board move, branch and draft pull request with a local
stand-in for the contract author or planner. It uses no model or Docker image.
The output is a receipt for the rehearsal. **Close the demo PR without merging.**
The merge transition is tested with an in-memory project.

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

The branch name identifies the issue and stage. The first file freezes the intent.
A failed command records its outcome and earliest retry time on the branch.
Dispatch manually after the delay to retry within the configured cap. There is
no automatic retry timer yet. A saved result lets a later dispatch open the PR
without rerunning the command. An existing PR, even a closed one, stops replay.
Use a new issue for a new rehearsal.

An eligible contract merge is checked against the writer, branch, PR number,
merge state and intent on main. The same run advances the card and starts the
planner rehearsal. The short path also accepts a directly queued test issue.
This shortcut is only safe for the fixed simulation.

## Before running a model

The subprocess wrapper is **not a sandbox**. It runs only the checked-in
simulator. Do not substitute an agent command. A real run needs a fresh Docker
Sandbox, the subscription mixin, locked inputs, scanning before publication,
and separate credentials for publishing. The current snapshot commit and
failure files are rehearsal bookkeeping, not the final implementation PR layout.

Role descriptions live in `pipeline/roles/`. Project model choices live in
`pipeline.toml`. Implementation waits for a judge decision on the plan commit.
A future advisory reviewer should run in a fresh session after checks pass,
read the exact commit and project guidelines, and return findings for the judge
to publish. Neither implementation nor reviewer runs are enabled in this draft.

Run locally with `python3 -m unittest discover pipeline/launcher`.
