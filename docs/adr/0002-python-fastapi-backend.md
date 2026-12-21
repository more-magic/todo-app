---
number: 2
title: "One backend for the web app and MCP"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0002: One backend for the web app and MCP

Depends on: none

## Context

The web app comes first. The next interface will let assistants work with the same tasks through MCP. Both interfaces must enforce the same ownership checks and apply the same rules when a task changes.

A hosted Postgres service can expose tables through a REST API. That would save us a server for the web app alone, but we would still need to build the MCP interface.

## Decision

Use one Python backend for both interfaces. FastAPI exposes the REST API. The REST and MCP handlers call the same application services for task operations and access checks.

FastAPI generates an OpenAPI schema that we use to build the web app’s TypeScript client. Python also matches the pipeline tooling.

## Alternatives

- **Direct database API.** PostgREST or the Neon Data API would simplify the first release. Sharing rules with MCP would then require putting more logic in database functions and policies or repeating it in the MCP server.
- **Separate backends.** Each interface could evolve independently, but maintaining identical task and access rules across two services would add work.

## Consequences

- We run a backend service even though the web app itself can use static hosting.
- We can test task behavior once at the service level and check each interface against the same expectations.
- We commit the generated OpenAPI schema so changes to the API are visible in review.

## Revisit when

- MCP needs a different runtime or deployment lifecycle from the REST API.
