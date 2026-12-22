#!/usr/bin/env bash
# Install Docker Sandbox on a disposable GitHub-hosted Ubuntu runner.
set -euo pipefail
test -c /dev/kvm || { echo "Docker Sandbox requires a KVM device"; exit 1; }

if command -v sbx >/dev/null; then
  echo "Docker Sandbox is preinstalled. Skipping package setup."
else
  echo "Docker Sandbox is missing. Installation required."
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc >/dev/null
  echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable' |
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -qq
  sudo apt-get install -y docker-sbx
fi
sbx --version

# A group change would only apply to new sessions. Grant this runner immediate access.
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  if ! command -v setfacl >/dev/null; then
    sudo apt-get update -qq
    sudo apt-get install -y acl
  fi
  sudo setfacl -m "u:$(id -u):rw" /dev/kvm
fi

# Probe with the same unprivileged user that will run sbx.
python3 -c 'import os; os.close(os.open("/dev/kvm", os.O_RDWR))'
echo "Runner opened /dev/kvm for reading and writing."
