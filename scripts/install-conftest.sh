#!/usr/bin/env bash
set -euo pipefail
destination="${1:-.tools}"
mkdir -p "$destination"
archive="$destination/conftest.tar.gz"
curl --fail --silent --show-error --location \
  https://github.com/open-policy-agent/conftest/releases/download/v0.71.1/conftest_0.71.1_Linux_x86_64.tar.gz \
  --output "$archive"
printf '%s  %s\n' c3f6b2a753bd56e377a1e51a95ae3e057f926f2e9139f7d5b5dfbbaf810f7985 "$archive" | sha256sum --check --status
tar -xzf "$archive" -C "$destination" conftest
"$destination/conftest" --version
