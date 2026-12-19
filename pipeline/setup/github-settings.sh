#!/usr/bin/env bash
# Apply the pipeline's GitHub settings to an existing repository. Safe to run again:
# rulesets and the Actions policy are matched by name and updated in place.
# Needs gh (logged in as a repository admin) and jq.
#
# Usage: github-settings.sh [--dry-run] OWNER/REPO JUDGE_APP_SLUG WRITER_APP_SLUG
#
# Afterwards a person stores the private key of each app; see the end of this script.
set -euo pipefail

dry_run=false
if [[ "${1:-}" == --dry-run ]]; then dry_run=true; shift; fi
if [[ $# -ne 3 ]]; then echo "usage: $0 [--dry-run] OWNER/REPO JUDGE_APP_SLUG WRITER_APP_SLUG" >&2; exit 2; fi
repo=$1
judge_slug=$2
writer_slug=$3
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

environment() { # NAME APP_SLUG: a place for the app's key that only the default branch can use
  local client_id branches=""
  client_id=$(gh api "apps/$2" --jq .client_id)
  send PUT "repos/$repo/environments/$1" \
    '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}'
  if gh api "repos/$repo/environments/$1" --silent 2>/dev/null; then
    branches=$(gh api "repos/$repo/environments/$1/deployment-branch-policies" --jq '.branch_policies[].name')
  fi
  if ! grep -qxF "$default_branch" <<<"$branches"; then
    send POST "repos/$repo/environments/$1/deployment-branch-policies" \
      "$(jq -n --arg name "$default_branch" '{name: $name, type: "branch"}')"
  fi
  if $dry_run; then
    echo "would set the variable ${1^^}_CLIENT_ID=$client_id in the environment $1"
  else
    gh variable set "${1^^}_CLIENT_ID" --repo "$repo" --env "$1" --body "$client_id"
  fi
}

judge_id=$(gh api "apps/$judge_slug" --jq .id)
default_branch=$(gh api "repos/$repo" --jq .default_branch)

send PATCH "repos/$repo" "$(cat "$templates/repository.json")"
send PUT "repos/$repo/private-vulnerability-reporting"
send PUT "repos/$repo/actions/permissions/workflow" \
  '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":false}'
upsert "repos/$repo/actions/policies" '.policies[]' "$(cat "$templates/actions-policy.json")"
upsert "repos/$repo/rulesets" '.[]' "$(cat "$templates/ruleset-branches.json")"
upsert "repos/$repo/rulesets" '.[]' "$(cat "$templates/ruleset-tags.json")"
environment judge "$judge_slug"
environment writer "$writer_slug"
# Last, because from here on main only changes through pull requests.
upsert "repos/$repo/rulesets" '.[]' "$(jq --argjson id "$judge_id" \
  '(.rules[] | select(.type == "required_status_checks").parameters.required_status_checks[].integration_id) = $id' \
  "$templates/ruleset-main.json")"

cat <<END
Still to do by a person, for each app: create a private key in the app's settings, then
  gh secret set JUDGE_PRIVATE_KEY --repo $repo --env judge < KEY_FILE
  gh secret set WRITER_PRIVATE_KEY --repo $repo --env writer < KEY_FILE
and delete the key files.
END
