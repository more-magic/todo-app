#!/usr/bin/env bash
# Run on the disposable host before starting or restarting a sandbox.
set -euo pipefail
test -c /dev/kvm || { echo "Docker Sandbox requires a KVM device"; exit 1; }
# A group change would only apply to new sessions. Grant this runner immediate access.
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  echo "Restoring KVM access for the current runner"
  if ! command -v setfacl >/dev/null; then
    sudo apt-get update -qq
    sudo apt-get install -y acl
  fi
  sudo setfacl -m "u:$(id -u):rw" /dev/kvm
fi

# Probe with the same unprivileged user that will run sbx.
python3 -c 'import os; os.close(os.open("/dev/kvm", os.O_RDWR))'
echo "Runner opened /dev/kvm for reading and writing."
