# github-settings.sh removes the required check ci-ok from the main ruleset

### Goal

Running `pipeline/setup/github-settings.sh` again removes the required check `ci-ok` from the `main` ruleset. After that, a pull request can merge when CI fails. The script says it is safe to run again, so it must keep this check.

There are two causes:

- `pipeline/setup/templates/ruleset-main.json` lists only the required check `policy`. The script replaces the live ruleset with this template, so `ci-ok` is lost.
- The script gives every required check the ID of the judge app. This is correct for `policy`, but `ci-ok` comes from GitHub Actions, which has app ID 15368. Adding `ci-ok` to the template is therefore not enough: GitHub would wait for a `ci-ok` result from the judge app, which never sends one, and pull requests would be blocked.

Decision: the template requires both `policy` and `ci-ok`. Each check is tied to the app that reports it. A repository that uses this template must therefore have a CI job named `ci-ok`. In this repository, the job is in `.github/workflows/ci.yml`.

### Out of scope

- The CI jobs in `.github/workflows/ci.yml`.
- The other rules in the `main` ruleset, and the other rulesets.
- How the script finds the ID of the judge app.

### What "done" means

A maintainer can run the script again on this repository, and `main` still requires both `policy` and `ci-ok`. `policy` is accepted only from the judge app, and `ci-ok` only from GitHub Actions.

### Confirmed examples

- When the live `main` ruleset requires `policy` and `ci-ok`, and I run `pipeline/setup/github-settings.sh --dry-run more-magic/todo-app`, the ruleset it would send requires only `policy`, but it should require `policy` with the ID of the judge app and `ci-ok` with ID 15368.
- When `ci-ok` is added to the template without changing the script, `ci-ok` gets the ID of the judge app, but it should get ID 15368.

### Caused by

#25

