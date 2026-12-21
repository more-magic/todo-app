---
number: 3
title: "Neon as the hosted Postgres"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0003: Neon as the hosted Postgres

Depends on: none

## Context

Facts checked in the providers' documentation on 19 December 2026:

- Neon's free plan has 100 projects, each with 1 GB of storage and 100 compute hours a month. The database sleeps after 5 minutes without use and wakes by itself.
- Neon also offers login (see ADR-0004), which works only with Neon's own database.
- A Neon branch is a separate copy of the database, with its own login data, for development and trials.
- Supabase's free plan has 2 projects with 500 MB each, paused after a week without use. Nhost's free plan has 1 project, also paused after a week.
- The project had no self-hosted database or backup setup at the time.

## Decision

We chose Neon because its free plan covers the expected use of this example app and includes hosted PostgreSQL. That choice also settles the database engine. We can run the same engine locally for development and automated tests.

## Alternatives

- **Supabase:** fewer and smaller free projects, and a free project pauses after a week without use.
- **Nhost:** one free project, also paused after a week.
- **A Postgres container on the maintainer's own server:** full control, but it needs hosting, backups and a separate login service.

## Consequences

- The data is stored with an outside company, in the region chosen when the project is created.
- The first request after a pause is slower, because the database must wake.
- Automated tests do not use Neon. They use an ordinary Postgres container, because the job that runs a change's code holds no secrets and the agents' sandbox cannot reach an outside database.
- Moving away later is an ordinary Postgres export, except for the login data (see ADR-0004).

## Revisit when

- The free limits are close: 1 GB of storage or 100 compute hours a month.
- The app is hosted publicly and needs a guaranteed service level or backups beyond the free plan.

## Sources

- [Neon plans](https://neon.com/docs/introduction/free-plan)
- [Supabase pricing](https://supabase.com/pricing)
- [Nhost pricing](https://nhost.io/pricing)
