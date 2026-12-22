#!/usr/bin/env bash
# Builds the production image, starts it and checks the running container. Needs Docker.
set -euo pipefail
cd "$(dirname "$0")"

image=todo-backend:test
container="todo-backend-test-$$"
commit=$(git rev-parse HEAD)

# Shows the container's log if a check failed, and always removes the container.
clean_up() {
  local exit_code=$?
  if ((exit_code != 0)); then
    docker logs "$container" || true
  fi
  docker rm --force "$container" >/dev/null 2>&1 || true
}

# Stops the script unless the actual value equals the expected one.
expect_equal() {
  local description=$1 actual=$2 expected=$3
  if [[ "$actual" != "$expected" ]]; then
    echo "$description: expected $expected, got $actual" >&2
    exit 1
  fi
}

docker build --build-arg BUILD_COMMIT="$commit" --tag "$image" .

trap clean_up EXIT
docker run --detach --name "$container" --publish 127.0.0.1::8000 "$image"
url="http://$(docker port "$container" 8000/tcp)"

# Retry while the server starts.
curl --fail --silent --show-error --max-time 2 --retry 30 --retry-delay 1 --retry-all-errors "$url/livez"
curl --fail --silent --show-error --max-time 5 "$url/readyz"
status=$(curl --fail --silent --show-error --max-time 5 "$url/status")
expect_equal "/status" "$status" "{\"commit\":\"$commit\"}"

user_id=$(docker exec "$container" id -u)
expect_equal "User ID" "$user_id" 10001

echo
echo "The image works."
