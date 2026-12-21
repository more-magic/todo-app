#!/usr/bin/env bash
# Apply the pipeline's GitHub settings to an existing repository. Safe to run again:
# rulesets and the Actions policy are matched by name and updated in place.
# Needs gh (logged in as a repository admin) and jq.
#
# Usage: github-settings.sh [--dry-run] OWNER/REPO
#
# Run register_apps.py first: the main ruleset needs the judge app's ID.
set -euo pipefail

dry_run=false
if [[ "${1:-}" == --dry-run ]]; then dry_run=true; shift; fi
if [[ $# -ne 1 ]]; then echo "usage: $0 [--dry-run] OWNER/REPO" >&2; exit 2; fi
repo=$1
templates="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/templates"

send() { # METHOD ENDPOINT [JSON]
  if $dry_run; then
    echo "would $1 $2"
    if [[ -n "${3:-}" ]]; then jq . <<<"$3"; fi
  elif [[ -n "${3:-}" ]]; then
    gh api -X "$1" "$2" --input - --silent <<<"$3"
    echo "done: $1 $2"
  else
    gh api -X "$1" "$2" --silent
    echo "done: $1 $2"
  fi
}

upsert() { # ENDPOINT LIST_FILTER JSON
  local name id
  name=$(jq -r .name <<<"$3")
  id=$(gh api "$1?per_page=100" | jq -r --arg n "$name" "$2 | select(.name == \$n) | .id")
  if [[ -n "$id" ]]; then send PUT "$1/$id" "$3"; else send POST "$1" "$3"; fi
}

# The judge app is found by the client ID that register_apps.py stored, not by its name.
judge_client_id=$(gh api "repos/$repo/environments/judge/variables/JUDGE_CLIENT_ID" --jq .value)
judge_id=$(gh api "orgs/${repo%%/*}/installations" --paginate \
  --jq ".installations[] | select(.client_id == \"$judge_client_id\") | .app_id")
if [[ -z "$judge_id" ]]; then echo "The judge app is not installed; run register_apps.py first." >&2; exit 1; fi

send PATCH "repos/$repo" "$(cat "$templates/repository.json")"
send PUT "repos/$repo/private-vulnerability-reporting"
send PUT "repos/$repo/actions/permissions/workflow" \
  '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":false}'
upsert "repos/$repo/actions/policies" '.policies[]' "$(cat "$templates/actions-policy.json")"
upsert "repos/$repo/actions/policies" '.policies[]' "$(cat "$templates/actions-policy-claude-review.json")"
upsert "repos/$repo/rulesets" '.[]' "$(cat "$templates/ruleset-branches.json")"
upsert "repos/$repo/rulesets" '.[]' "$(cat "$templates/ruleset-tags.json")"
# Last, because from here on main only changes through pull requests.
upsert "repos/$repo/rulesets" '.[]' "$(jq --argjson id "$judge_id" \
  '(.rules[] | select(.type == "required_status_checks").parameters.required_status_checks[].integration_id) = $id' \
  "$templates/ruleset-main.json")"

