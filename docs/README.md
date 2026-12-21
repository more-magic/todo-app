# Documentation

What must be true is protected: changes need the maintainer's approval. How things are done today is open: an agent may change it, and one that finds a page out of date fixes it in the same pull request. `pipeline.toml` names the open folders.

| Place | What goes there | Who reads it | Changes |
| --- | --- | --- | --- |
| `vision.md` | What the application is for and for whom | Everyone | Protected |
| `adr/` | Architecture decision records: rare records of significant decisions whose reasons would otherwise be lost | Maintainers, agents | Protected |
| `architecture/` | How the system is built, and the rules that keep it that way | Developers, agents | Protected |
| `guidelines/` | Rules the code must follow, such as security, API design, backups | Developers, agents, reviewers | Protected |
| `process/` | How this project works, where it differs from the defaults in `pipeline/process/` | Maintainers, agents | Protected |
| `reference/` | Facts to look up: the API, configuration, data fields | Developers, people who connect other software | Open |
| `user-guide/` | How to use the application | People who use the application | Open |
| `operations/` | How to install, run, update, back up and restore the application | Whoever runs the server | Open |
| `development/` | How to set up, build, test and change the code; commands rather than paragraphs | Developers, agents | Open |

A folder is created with its first page; the four open folders exist already, each with a short README.
