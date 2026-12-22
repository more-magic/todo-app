1. `pipeline/setup/templates/ruleset-main.json` is valid JSON. Its `required_status_checks` rule lists exactly two checks, with contexts `policy` and `ci-ok`.
2. The template ties `ci-ok` to GitHub Actions: its `integration_id` is the integer 15368.
3. The template leaves `policy` for the script to fill in with the judge app ID. It must not be 15368 or missing, and it must not be hard-coded to a different app.
4. `pipeline/setup/github-settings.sh` sets the judge app ID only on the `policy` check. It must not assign the judge ID to every required check, and `ci-ok` must keep 15368 in the ruleset it sends. The dry-run output for `more-magic/todo-app` therefore shows `policy` with the judge ID and `ci-ok` with 15368.
5. The other rules in the `main` ruleset are unchanged: `deletion`, `non_fast_forward`, `pull_request`, and `required_status_checks` with `strict_required_status_checks_policy` true. The ruleset's name, target and bypass actors are also unchanged. The other templates, the CI jobs, and the way the script finds the judge app ID are untouched.
6. `.github/workflows/ci.yml` still has a job named `ci-ok`, because the template depends on it.

Assumptions:
- The `policy` placeholder stays a string such as `JUDGE_APP_ID` in the template. The script replaces it at run time.
- Tests inspect files statically. They do not run the script, because that would need gh, jq and the network.

Open questions:
- Does the script keep a placeholder for `policy`, or does it add the judge ID some other way? The tests accept either, as long as the template does not hard-code a wrong ID for `policy`.