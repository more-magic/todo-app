# Add a short AGENTS.md and import it from CLAUDE.md

### Goal

Give coding agents one short starting point at the repository root. Keep the guidance in `AGENTS.md` and have `CLAUDE.md` import it so the two cannot drift.

### Out of scope

Changing the existing documentation, decisions, application, pipeline or agent settings. Avoid restating project history or copying rules from the linked documents.

### What "done" means

The root `AGENTS.md` is a compact list of relative Markdown links with a brief explanation of when each document is useful. It covers the vision, system architecture, decision policy and ADR index. The root `CLAUDE.md` contains only the import. All links resolve from the repository root.

### Confirmed examples

- An agent checking product scope can find the vision. An agent tracing component boundaries can find the system architecture.
- An agent considering a decision can find the policy for when to write an ADR and the index of existing decisions in the ADR directory.
- The coding agent finds the current documents in the repository and verifies the links against the checkout.
- The entire content of `CLAUDE.md` is one line, `@AGENTS.md`.

