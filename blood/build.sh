#!/usr/bin/env bash
# The native analyzer and both locked dependencies are compiled by Blood.
set -euo pipefail
cd -- "$(dirname -- "$0")"
# Release binaries also run on x86_64 machines without AVX2.
export BLOOD_CPU=generic
version=$(sed -n 's/^ *toolchain: "\([^"]*\)"/\1/p' package.blood)
[[ $(blood --version) == "blood $version "* ]] || { echo "Build requires Blood $version." >&2; exit 1; }
flags=()
if [[ ${BLOOD_OFFLINE:-0} == 1 ]]; then flags+=(--offline); fi
# A fresh machine must populate Blood's package cache before frozen
# verification can read the upstream workspace. Never compile a new lock.
locked=$(sha256sum package.lock)
blood pkg fetch "${flags[@]}"
[[ $(sha256sum package.lock) == "$locked" ]] || { echo 'Dependency lock changed during fetch.' >&2; exit 1; }
blood pkg fetch --offline --frozen
blood check
blood lint --frozen ./*.blood
blood test --frozen
blood test --release --frozen
mkdir -p bin
blood build --release --frozen -o bin/theme-report
bin/theme-report version
