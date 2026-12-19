# Vision

## Purpose

The app is one trusted place for everything a person has to do. It makes it quick to write a task down, and easy to see what to do today.

It is also the example application of the agent-driven delivery pipeline in the same repository. Real use gives the pipeline real requirements, real defects and a real history to learn from. When the two roles conflict, the needs of the app's users decide.

## For whom

- **The maintainer**, who will use it.
- **Anyone who wants to use it.** Registration is open: whoever finds the app can start using it. Each user's tasks are private.

## First version

- **Inbox.** New tasks go here first, without sorting.
- **Today view.** It shows every task that has a deadline today or the label "today". Tasks with a missed deadline appear there too.
- **Labels and projects** to organise tasks. Labels say where or how a task can be done; projects group the tasks that lead to one result. Users create their own.
- **Login** with an account people already have. The app is not an authentication provider itself and stores no passwords. Which providers it accepts, such as Google or GitHub, is decided when login is built. A user can never read another user's tasks.
- **One web app** for the computer and the phone. On the phone it has a mobile layout and can be installed as a progressive web app. Android is enough for now. It needs an internet connection.

**It is good enough when** the maintainer has used it for two weeks as the only task list.

## Later

The MCP interface comes directly after the first version. The rest is built when real use shows the need, probably in this order.

1. An MCP interface, so that AI assistants can work with the tasks. Access tokens can be limited, for example to reading only.
2. Tasks that repeat by themselves, and tasks that stay hidden until a date.
3. A weekly review that shows projects without progress.
4. A setup wizard. It asks new users how they want to work and offers labels to create. It can offer lists and projects in the same way, and every suggestion can be skipped.

### Before the app is hosted publicly

Strangers would then store personal data on the server. These are needed first, and not earlier:

- Users can delete their account with all its data, and download their own tasks.
- Each user has limits, so that one account cannot fill or block the server.
- New registrations can be stopped with one switch.
- A short privacy page says what is stored, why, and whom to contact.

## Left out

- Public hosting: not planned at the moment.
- A native mobile app, offline use with sync, and calendar or email integration: not at first.
- Shared projects and assigning tasks to other people.
- AI agents inside the app. No use is named yet. An assistant connected through the MCP interface may be enough.

## Principles

- **The app suggests, the user decides.** It offers a way of working and does not force one.
- **Writing a task down is always quick.** Sorting can wait.
- **The phone and the computer show the same app.** Only the layout differs.
- **The same rules everywhere.** The web app and the MCP interface use the same rules on the server.
- **Simple first.** Between two solutions, take the simpler one.
- **Its own identity.** The app has its own name, look and texts, and does not copy those of another product.

## Qualities that matter

In this order:

1. **Correct and predictable.** No task is lost or changed without the user's action.
2. **Secure and robust.** Users are separated from each other. Tasks are backed up, and restoring a backup has been tried.
3. **Neat.** Little code, few dependencies, and it runs well on a small server.

## Fixed points

- FastAPI, a Postgres database for storage, and a small TypeScript page.
- It runs with Docker Compose on the maintainer's own small server.
