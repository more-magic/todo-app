#!/usr/bin/env bash
# Install Docker Sandbox on a disposable GitHub-hosted Ubuntu runner.
set -euo pipefail
sbx_path=$(command -v sbx || true)
if [[ -n "$sbx_path" ]]; then
  echo "Docker Sandbox is preinstalled. Skipping package setup."
  sbx --version
else
  echo "Docker Sandbox is missing. Installation required."
fi

test -e /dev/kvm || { echo "Docker Sandbox requires KVM"; exit 1; }
if [[ -n "$sbx_path" ]]; then exit 0; fi

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc >/dev/null
echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable' |
  sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update -qq
sudo apt-get install -y docker-sbx
sbx --version
