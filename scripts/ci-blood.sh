#!/usr/bin/env bash
# Fetch the pinned Linux toolchain into a disposable CI runner directory.
set -euo pipefail
: "${RUNNER_TEMP:?Use a temporary runner directory}"
: "${GITHUB_PATH:?Requires a step path file}"
version=0.0.19
digest=1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8
archive="blood-$version-linux-x86_64.tar.gz"
dest=$(mktemp -d "$RUNNER_TEMP/blood.XXXXXX")
curl -fsSL --retry 3 --proto '=https' --tlsv1.2 \
    "https://github.com/anomalyco/blood/releases/download/v$version/$archive" -o "$dest/$archive"
printf '%s  %s\n' "$digest" "$dest/$archive" | sha256sum --check -
tar -xzf "$dest/$archive" -C "$dest"
"$dest/blood" --version
printf '%s\n' "$dest" >> "$GITHUB_PATH"
