#!/usr/bin/env bash
# Only a disposable copy of tracked files enters the VM. stdout is reserved for the result.
set -euo pipefail
workspace=$1
model=$2
kit=$(realpath "$(dirname "$0")/claude-subscription")
name=contract-author
token=$CLAUDE_CODE_OAUTH_TOKEN
unset CLAUDE_CODE_OAUTH_TOKEN
exec 3>&1 1>&2
trap 'echo "Sandbox setup or author failed at line $LINENO" >&2' ERR
printf '%s' "$DOCKER_TOKEN" | sbx login --username "$DOCKER_USERNAME" --password-stdin
unset DOCKER_TOKEN
sbx policy init balanced
sbx policy allow network '**' --method GET
mkdir -p "$HOME/.config/sbx"
cat > "$HOME/.config/sbx/credentials.yaml" <<'YAML'
bindings:
  claude-subscription:
    apiKey:
      domains: [api.anthropic.com]
YAML
sbx create --name "$name" --kit "$kit" shell "$workspace"
trap 'sbx rm -f "$name" || true' EXIT
sbx secret set claude-subscription --sandbox "$name" --force -t "$token" >/dev/null 2>&1
unset token
sbx stop "$name"
echo "Checking runner access after stopping the sandbox"
bash "$(dirname "$0")/ensure-kvm-access.sh"
echo "Restarting the sandbox with the subscription binding"
sbx exec "$name" true
echo "Sandbox restarted. Installing Claude Code"
sbx exec "$name" bash -c 'set -eo pipefail; test "$CLAUDE_CODE_OAUTH_TOKEN" = proxy-managed; curl -fsSL https://claude.ai/install.sh | bash -s 2.1.351'
sbx exec -w "$workspace" "$name" bash -c '
  set -eu
  test "$CLAUDE_CODE_OAUTH_TOKEN" = proxy-managed
  test -s .contract-input/intent.md
  exec "$HOME/.local/bin/claude" -p "$(cat .contract-input/role.md)" \
    --model "$1" --max-turns 16 --output-format json \
    --tools Read,Glob,Grep --allowedTools Read,Glob,Grep --setting-sources user
' bash "$model" >&3 2>/dev/null
