# Architecture decision records

An architecture decision record (ADR) explains a single decision and why it made sense at the time. This format follows Michael Nygard’s approach. Refer to a record by its number, for example ADR-0003.

See the [decision log](../process/decision-log.md) for how to create and maintain records.

## What a record looks like

```markdown
---
number: 6
title: "Short name of the decision"
status: accepted
decided_on: 2027-01-15
superseded_by: null
---

# ADR-0006: Short name of the decision

## Context

Describe the needs, constraints and assumptions that shaped the decision. Date the facts that may change.

## Decision

State the choice and the reasons that mattered most.

## Alternatives

- For each alternative, explain what counted for and against it and why it was set aside.

## Consequences

- Describe the benefits and trade-offs of the choice.

## Revisit when

- Identify what to check again if circumstances change or new options emerge.

## Sources

- A link to a fact the record relies on.
```

- **File name:** `NNNN-short-slug.md`, a four-digit number and a few lowercase words joined by dashes. Published numbers stay fixed and are never reused. Gaps are allowed.
- **Front matter,** in this order: `number`, `title` (quoted), `status`, `decided_on`, `superseded_by` (`null` when none).
- **Status:** `accepted`, `superseded` or `retired`. The original decision is dated `decided_on`. Later updates are dated separately.
- **Related records.** Link to other decisions where relevant. An optional `Depends on` line lists older records.
- **Updates:** dated notes below the heading. Only a `superseded` record names a successor in `superseded_by`.
- **Sections.** Use the order shown for accepted records. Superseded and retired records need only the front matter, heading and dated note with a link to the last full version. `Revisit when` is a hint and starts nothing by itself. `Sources` is optional.

## Index

Each entry links to a decision record. The labels `superseded by` and `retired` identify decisions that no longer apply.

<!-- Start of the list written by pipeline/adr/adr.py index. Do not edit it by hand. -->

- [ADR-0001](./0001-postgres-as-database.md) Postgres as the database
- [ADR-0002](./0002-python-fastapi-backend.md) Python and FastAPI for the backend
- [ADR-0003](./0003-neon-hosted-postgres.md) Neon as the hosted Postgres
- [ADR-0004](./0004-neon-auth-for-login.md) Neon Auth for login, with Clerk as the fallback
- [ADR-0005](./0005-svelte-for-web-page.md) Svelte for the web page
