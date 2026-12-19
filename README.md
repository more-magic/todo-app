# To-do app

A to-do app and the reference implementation of an agent-driven delivery pipeline: agents write the contract, plan, code and review; plain code decides; the maintainer approves where it matters.

- `pipeline/`: the pipeline; it never refers to the app.
- `app/`: the example application (not started).

Status: early. The judge runs in shadow mode: it records the risk class of each pull request, and the maintainer approves every change. The rest of the pipeline does not run yet.
