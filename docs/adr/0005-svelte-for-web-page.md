---
number: 5
title: "Svelte for the web page"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0005: Svelte for the web page

Depends on: ADR-0002

## Context

- The web page is small: inbox, today view, labels and projects, with a phone layout, and it can be installed as an app on Android.
- It talks only to the FastAPI backend, through a TypeScript client generated from the backend's API schema. It has no server part of its own.
- Neat is one of the app's three most important qualities: little code and few dependencies.

## Decision

The web page is written in Svelte, with TypeScript.

## Alternatives

- **React:** the most widely used, so it has the most examples, but it needs more code and sends more to the phone.
- **Plain TypeScript:** no framework to update, but lists, forms and changing views need more code of our own.

## Consequences

- Neon has no guide for Svelte, so the page uses Neon's general JavaScript library for login (see ADR-0004).
- Whether SvelteKit is used to build the page is decided in the software architecture.

## Revisit when

- Agents make noticeably more mistakes in Svelte code than expected.
