---
number: 4
title: "Neon Auth for web login"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0004: Neon Auth for web login

Depends on: ADR-0002, ADR-0003

## Context

Facts checked in the providers' documentation on 19 December 2026:

- People log in only with accounts they already have. The app is not an authentication provider and stores no passwords.
- The main reason for the MCP interface is that people can use their tasks from the Claude or ChatGPT plan they already have, also on the phone. Both need a standard OAuth login for the MCP server, and both can identify themselves with a client metadata document (CIMD).
- Neon Auth (Neon's managed Better Auth) supports Google and GitHub, keeps its data in the app's Neon database, and signs tokens that a backend can check with public keys.
- Neon Auth can also issue tokens to MCP clients, with CIMD on by default and dynamic client registration as an option. This feature is marked beta. We write the login page and the page where a user approves an assistant. Its permissions are fixed and do not include a limit to reading.
- Clerk offers the same for MCP as a finished feature and hosts these pages itself, but it is a second company next to the database provider.

## Decision

Use Neon Auth for Google and GitHub sign-in directly from the web app. Disable email and password login. Neon already hosts the database, and its OAuth support offers a way to add MCP without building our own authorization server or login proxy. We will decide how to authorize assistants when we build that interface.

## Alternatives

- **Clerk from the start:** the most finished MCP support and no pages to write, but a second company and a second place where user data lives.
- **Auth0:** MCP support is generally available, but it has the most settings to understand, and it is also a second company.
- **Supabase Auth:** works only with Supabase's database (see ADR-0003), and offers no CIMD.
- **Login written in our backend with a library:** no outside service for the web page, but for the MCP interface the app would have to issue tokens itself and become an authentication provider.

## Consequences

- The backend verifies tokens and maps each external identity to an internal user ID. It enforces task ownership independently of the login provider.
- Direct browser login depends on session cookies working across sites. Test sign-in and renewal on Android and desktop with the web app and Neon Auth on their intended domains.
- Google and GitHub each need a login registration for real use. Neon's shared Google registration is for development only.

## Revisit when

- Browser restrictions prevent reliable sign-in or session renewal.
- Neon's OAuth support cannot meet the needs of the MCP clients or the permissions we choose.

## Sources

- [Neon Auth: OAuth provider](https://neon.com/docs/auth/guides/plugins/oauth-provider)
- [Neon Auth: set up OAuth](https://neon.com/docs/auth/guides/setup-oauth)
- [Claude: authentication for connectors](https://claude.com/docs/connectors/building/authentication)
- [ChatGPT apps: authentication](https://developers.openai.com/apps-sdk/build/auth)
- [Clerk: client ID metadata documents](https://clerk.com/changelog/2026-09-17-client-id-metadata-documents-ga)
