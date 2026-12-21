# Architecture decision records

An architecture decision record (ADR) is a short record of one architectural decision, after the style of Michael Nygard. It keeps the intent of the decision and why it was taken, as things stood on the day it was taken. How the system is built today is described in [`../architecture/`](../architecture). A record explains; it does not command. Documentation refers to a record as ADR-NNNN, for example ADR-0003.

Each line: the record and its title. `superseded by` and `retired` mark records that no longer apply.

<!-- Start of the list written by pipeline/adr/adr.py index. Do not edit it by hand. -->

- [ADR-0001](./0001-postgres-as-database.md) Postgres as the database
- [ADR-0002](./0002-python-fastapi-backend.md) Python and FastAPI for the backend
- [ADR-0003](./0003-neon-hosted-postgres.md) Neon as the hosted Postgres
- [ADR-0004](./0004-neon-auth-for-login.md) Neon Auth for login, with Clerk as the fallback
- [ADR-0005](./0005-svelte-for-web-page.md) Svelte for the web page

<!-- End of the list. -->

## When to write a record

Rarely, and never automatically. A record is written only when both are true:

- The decision is architecturally significant: it shapes the system's structure or a quality such as security or reliability, or it is costly to reverse.
- Its reasons lie outside the repository, so they would be lost without a record.

Choosing an authentication provider is an example. Renaming a field is not.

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

Depends on: ADR-0002, ADR-0003

## Context

The circumstances: expected requirements, constraints, and facts that can change, with their date.

## Decision

The choice.

## Alternatives

- An option considered, and why it was not chosen.

## Consequences

- What follows from the choice, good and bad.

## Revisit when

- A sign that the decision may need another look.

## Sources

- A link to a fact the record relies on.
```

- **File name:** `NNNN-short-slug.md`, a four-digit number and a few lowercase words joined by dashes. Numbers are sequential and never reused.
- **Front matter,** in this order: `number`, `title` (quoted), `status`, `decided_on`, `superseded_by` (`null` when none).
- **Status:** `proposed`, `accepted`, `superseded` or `retired`. Everything in a record is true as of `decided_on`.
- **Depends on:** the older records this one builds on, or `none`. A `superseded` record names its successor in `superseded_by`.
- **Sections** in the order shown. `Revisit when` is a hint and starts nothing by itself. `Sources` is optional.
- **The list above** is written by `pipeline/adr/adr.py index`, and `pipeline/adr/adr.py check` checks the records and the list. How a record is created: [Decision log](../process/decision-log.md).
