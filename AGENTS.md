# To-do app

A to-do app that is also the reference implementation of an agent-driven delivery pipeline. `app/` holds the application and `pipeline/` the pipeline, which never refers to the app. Settings specific to this project are in `pipeline.toml`.

Read what your task needs:

- [Vision](docs/vision.md): what the app is for, what belongs in the first version and what comes later. Read it to judge scope.
- [System architecture](docs/architecture/system.md): the parts of the app, how they connect, and how login and task ownership work. Read it before changing how parts work together.
- [Decision log](docs/process/decision-log.md): who decides, and when and how to write a decision record. Read it when you face a consequential or hard-to-reverse choice.
- [Decision records](docs/adr/README.md): the decisions made so far and their reasons. If your task conflicts with one, raise it with the maintainer.
- [Development](docs/development/README.md): the commands to set up, run and check the code. Run the checks before you finish.
- [Issue writer](pipeline/roles/issue_writer.md): how to help the maintainer write an issue. Read it before you draft one.
- [Launcher](pipeline/launcher/README.md): how an issue on the board starts an agent.
- [Documentation overview](docs/README.md): where each kind of page belongs, and which folders need the maintainer's approval.
