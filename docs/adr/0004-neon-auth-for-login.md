---
number: 4
title: "Neon Auth for login, with Clerk as the fallback"
status: accepted
decided_on: 2026-12-19
superseded_by: null
---

# ADR-0004: Neon Auth for login, with Clerk as the fallback

Depends on: ADR-0002, ADR-0003

## Context

Facts checked in the providers' documentation on 19 December 2026:

- People log in only with accounts they already have. The app is not an authentication provider and stores no passwords.
- The main reason for the MCP interface is that people can use their tasks from the Claude or ChatGPT plan they already have, also on the phone. Both need a standard OAuth login for the MCP server, and both can identify themselves with a client metadata document (CIMD).
- Neon Auth (Neon's managed Better Auth) supports Google and GitHub, keeps its data in the app's Neon database, and signs tokens that a backend can check with public keys.
- Neon Auth can also issue tokens to MCP clients, with CIMD on by default and dynamic client registration as an option. This feature is marked beta. We write the login page and the page where a user approves an assistant. Its permissions are fixed and do not include a limit to reading.
- Clerk offers the same for MCP as a finished feature and hosts these pages itself, but it is a second company next to the database provider.

## Decision

Login uses Neon Auth, with Google and GitHub from the start. Login with email and password is switched off. The MCP interface uses Neon Auth too. Clerk is added if Neon's MCP support proves not good enough.

## Alternatives

- **Clerk from the start:** the most finished MCP support and no pages to write, but a second company and a second place where user data lives.
- **Auth0:** MCP support is generally available, but it has the most settings to understand, and it is also a second company.
- **Supabase Auth:** works only with Supabase's database (see ADR-0003), and offers no CIMD.
- **Login written in our backend with a library:** no outside service for the web page, but for the MCP interface the app would have to issue tokens itself and become an authentication provider.

## Consequences

- The backend has no login code of its own. It checks the token's signature with Neon's public keys and reads the user's identifier from it.
- The app's tables keep their own user record with that identifier and do not refer to Neon Auth's tables. Tests then run without Neon, and Clerk could be added without changing the tasks.
- The page and Neon Auth have different addresses. Some browsers block the session cookie in that case, so this is tested first; if it fails, the backend passes the login requests on to Neon.
- Read-only access for assistants has to be provided by the backend.
- Each of Google and GitHub needs a login registration of our own before real use. Neon's shared Google registration is for development only.

## Revisit when

- Neon's MCP support causes problems with Claude or ChatGPT, or stays in beta for long.
- The login cookie test fails and passing the requests on does not solve it.

## Sources

- [Neon Auth: OAuth provider](https://neon.com/docs/auth/guides/plugins/oauth-provider)
- [Neon Auth: set up OAuth](https://neon.com/docs/auth/guides/setup-oauth)
- [Claude: authentication for connectors](https://claude.com/docs/connectors/building/authentication)
- [ChatGPT apps: authentication](https://developers.openai.com/apps-sdk/build/auth)
- [Clerk: client ID metadata documents](https://clerk.com/changelog/2026-09-17-client-id-metadata-documents-ga)
