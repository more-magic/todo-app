# System architecture

The to-do app runs in a browser on desktop and Android. It is a single-page app built with Svelte and TypeScript. Users can install it as a progressive web app on Android. It needs an internet connection and keeps no persistent copy of tasks on the device.

## How the parts fit together

```mermaid
flowchart LR
  host["Static web host"]
  browser["Svelte app in the browser"]
  backend["FastAPI backend"]
  providers["Google or GitHub"]
  subgraph neon["Neon"]
    auth["Neon Auth"]
    db[("Postgres")]
  end

  host -->|HTML, JavaScript, CSS and assets| browser
  browser -->|Sign in| auth
  auth -->|Verify identity| providers
  auth -->|Users and sessions| db
  browser -->|REST requests with token| backend
  backend -->|Fetch public keys| auth
  backend -->|Read and write app data| db
```

The Svelte build produces static files. A separate static host serves them to the browser, so the frontend can use free static hosting. The web app handles navigation in the browser.

The backend runs on Python and FastAPI. The web app uses its REST API to load and change tasks, projects and labels. We generate the TypeScript client from FastAPI's OpenAPI schema.

The backend applies all business rules and handles requests without a background worker. A status endpoint identifies the running build.

The planned MCP interface will reuse the backend’s business rules and access checks for reading and changing tasks.

## Login and task ownership

1. The web app signs the user in directly through Neon Auth with Google or GitHub. Email and password login is disabled.
2. Neon Auth manages the session. The web app obtains a signed token from Neon Auth, renews it as needed and sends it with each request for user data.
3. The backend verifies the signature, issuer, intended audience and expiry before trusting the token. It uses the issuer and subject together to identify the corresponding app user.
4. The backend uses that user's internal ID to restrict every read and write to data the user owns.

Neon hosts PostgreSQL. The app keeps its own tables separate from Neon Auth's tables. Tasks, projects and labels belong to a permanent internal user ID that stays the same if the login provider changes.

The backend neither proxies sign-in nor issues tokens. It decides which operations each authenticated caller may perform.

## Backup and recovery

Back up the application data and the identity mappings needed to recover access to tasks. Before relying on the app for real tasks, restore a backup into a separate database and verify that users can still access their own tasks and only their own.

## Development and testing

Local development and automated tests use a Postgres container with the same major version as the hosted database. A local substitute signs tokens for test users. This lets agents exercise the backend without production credentials or access to Neon.

Tests run both in process and against the same backend image used in production. Test configuration selects the local token issuer. Production rejects test tokens and disables the seeding interface.

Acceptance tests use the public API. A test may seed data only when the public API cannot create the required state. Seeding never creates login sessions.

Before relying on direct browser login, verify sign-in and session renewal on Android and desktop against a separate Neon development branch. Repeat this check when login changes. The local substitute cannot reproduce browser restrictions on cross-site cookies.

See the [architecture decision records](../adr/README.md) for the alternatives considered and the reasons behind these choices.
