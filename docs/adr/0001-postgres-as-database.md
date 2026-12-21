---
number: 1
title: "Postgres as the database"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0001: Postgres as the database

Depends on: none

## Context

- The app stores users, tasks, labels and projects. Each item belongs to one user, and one user must never read another user's tasks.
- The most important quality is correctness: no task is lost or changed without the user's action. Database constraints help enforce this.
- The pipeline's design already assumed Postgres for the example application, and an earlier test showed it running inside the agents' sandbox.
- Several services offer a free hosted Postgres together with login (December 2026).

## Decision

The app stores its data in Postgres.

## Alternatives

- **SQLite:** one less service to run, but it is a file on one server, and the hosted services that also offer login are built on Postgres.
- **A document database:** the data is small and has clear relations between users, tasks, labels and projects, which a relational database fits better.

## Consequences

- Tests run against an ordinary Postgres container of the same main version as the hosted one.
- Database changes are made in steps, so that the previous version of the app still works after a rollback.

## Revisit when

- The app needs data that does not fit tables, such as large files.
