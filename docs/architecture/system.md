# System architecture

The parts of the to-do app, how they talk and where data lives. The structure inside the backend and the web page is described separately.

**In one sentence:** a Svelte web page in the browser, a FastAPI backend, and a Postgres database with login, both hosted by Neon. The MCP interface is added to the backend later.

## Choices

The reasons for the main choices are in the decision records ADR-0001 to ADR-0005 in [`../adr/`](../adr).

| Subject | Choice |
| --- | --- |
| Database | Postgres hosted by Neon |
| Login | Neon Auth, with both Google and GitHub from the start |
| Backend | FastAPI. Using the database directly as a REST API, without a backend, was considered and dropped. |
| Web page | Svelte |
| MCP interface | Our own, inside the FastAPI backend. Neon handles its login first. Clerk is added if Neon does not work well enough for it. |
| Background worker | None |

Not covered here: how devices reach the app, deployment and backups.

These rules also apply:

- FastAPI generates the API schema, and the page's API client (in TypeScript) is generated from it.
- There is one set of business rules, in the backend. Every interface uses it.
- A status endpoint shows which build is running.
- Acceptance tests use only the public interface, plus the seeding interface for states that it cannot create.
- One user can never read another user's tasks.

## The system

```mermaid
flowchart LR
  browser["Svelte page in the browser<br/>computer and phone"]
  assistant["AI assistant<br/>(later)"]
  app["FastAPI backend<br/>API, business rules, page files<br/>MCP interface (later)"]
  providers["Google and GitHub"]
  subgraph neon["Neon"]
    auth["Neon Auth<br/>login, sessions"]
    db[("Postgres<br/>users, tasks")]
  end

  browser -->|API, with login token| app
  browser -->|login| auth
  auth --> providers
  auth --> db
  app -->|reads and writes| db
  app -.->|gets public keys| auth
  assistant -.->|MCP| app
  assistant -.->|login| auth
```

| Part | What it does | Where it runs |
| --- | --- | --- |
| Svelte page | Shows the inbox, today view, labels and projects. Keeps no tasks on the device. | In the browser |
| FastAPI backend | Serves the API, applies the business rules, checks who the user is, and delivers the page's files | In the app's one container |
| Neon Auth | Handles the login with Google and GitHub, and keeps the sessions | At Neon |
| Postgres | Holds all data. Only the backend and Neon Auth use it. | At Neon |

## Login and data

1. The page sends the user to Neon Auth, which sends the user to Google or GitHub.
2. After the login, the page gets a signed token from Neon Auth. It is [valid for 15 minutes](https://neon.com/docs/auth/guides/plugins/jwt), and the page gets new ones by itself.
3. The page sends the token with every API call.
4. The backend checks the signature with Neon's public keys, and reads the user's identifier from the token.

The backend has no login code of its own, only this check. Login with email and password is switched off in Neon Auth, so that no passwords are stored.

**Data.** Neon Auth keeps its users and sessions in its own part of the same database. The app's tables are separate. They have their own user record, which stores the identifier from the token, and they do not refer to Neon Auth's tables. This has two benefits: the tests can run on an ordinary Postgres, and Clerk could be added later without changing the tasks.

**Free plan.** The [limits](https://neon.com/docs/introduction/free-plan), as of December 2026, are 1 GB of storage and 100 compute hours per project each month, about 400 hours of use at the smallest size. The database sleeps after 5 minutes without use, so the first request after a pause is slower.

## Local development and tests

Automated tests do not depend on Neon. The job that runs a change's code holds no secrets, the agent's sandbox does not allow a connection to an outside database, and a login at Google or GitHub cannot be automated reliably.

| Situation | Database | Login |
| --- | --- | --- |
| Tests in-process, the fast loop | Ordinary Postgres container | Test keys |
| Tests against the built image | Ordinary Postgres container | Test keys |
| Daily local development | Ordinary Postgres container | Test keys |
| Trying the real login | A Neon branch, which is a separate copy for development | Neon Auth with Google and GitHub |

**How test keys work.** The backend reads from its configuration whose tokens it accepts. In the running app that is Neon Auth. In the tests it is a small stand-in with its own keys, which signs tokens for test users. The built image is the same in both cases, and only the configuration differs. The test keys are never part of the running app's configuration, so a test token does not work there.

- The seeding interface creates only data, no login sessions.
- The Postgres container uses the same main version as Neon.
- The tests do not cover the real login. It needs a short check by hand when something about the login changes.

## The MCP interface, later

It is a second entrance to the same backend, at an address such as `/mcp`, with the same business rules and data.

**Login.** Neon Auth can [issue tokens to assistants](https://neon.com/docs/auth/guides/plugins/oauth-provider). The feature is marked beta. It needs two small pages in the web page: a login page and a page where the user approves the assistant. The backend checks these tokens in nearly the same way as those of the web page.

To settle when this work starts:

- **Read-only access.** Neon's permissions for assistants are fixed and do not include a limit to reading, so the backend would have to provide it.
- **A public address.** Claude and ChatGPT on the web and phone connect from their own servers, so the MCP address must then be reachable from the internet.
- **Neon or Clerk.** Clerk is the fallback if Neon's beta feature causes too many problems.

## To test first when building

**The login between two addresses.** The page and Neon Auth have different addresses, and Neon's session cookie belongs to Neon's address. Some browsers, such as Safari, [block such cookies](https://neon.com/docs/auth/guides/plugins/jwt). Test it on Android and on the computer before building more on it. If it fails, the backend can pass the login requests on to Neon, so that the browser sees only one address.

Neon has no guide for Svelte. Its general JavaScript library should work, and the same test shows whether it does.

**Needed for this test:** a Neon project, including the region where the data is stored, and one login registration each at Google and GitHub. Neon's shared Google registration is [for development only](https://neon.com/docs/auth/guides/setup-oauth).
