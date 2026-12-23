#!/usr/bin/env bash
# No build tools or language runtimes on PATH during installation or audit.
set -euo pipefail
archive=$(realpath -- "${1:?Pass the release tar.gz}")
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/home" "$work/bin"
tar -xzf "$archive" -C "$work"
bundle="$work/$(basename "$archive" .tar.gz)"
(cd "$bundle" && tail -n 2 BUILDINFO.txt | sha256sum --check -)
for tool in bash dirname sed head uname cp rm mktemp mkdir realpath grep cat mv cmp chmod install cut sha256sum rmdir; do
  ln -s "$(command -v "$tool")" "$work/bin/$tool"
done
(
  export PATH="$work/bin" HOME="$work/home" XDG_CACHE_HOME="$work/cache"
  unset OMARCHY_PATH BLOOD_HOME CARGO_HOME RUSTUP_HOME
  bash "$bundle/scripts/install.sh" --root "$HOME"
  installed="$HOME/.local/bin/theme-report"
  cmp "$bundle/bin/theme-report" "$installed"
  [[ $("$installed" version) == *" · Blood" ]]
  "$installed" audit "$root/fixtures/themes/minimal" --profile quattro-shell-2026-v1 --format json > "$work/report.json"
  bash "$bundle/scripts/uninstall.sh" --root "$HOME"
)
python3 - "$work/report.json" <<'PY'
import json, sys
report = json.load(open(sys.argv[1]))
assert report["schemaVersion"] == 2 and report["grade"] == "A" and report["state"] == "ready"
assert report["findings"][3]["evidence"]["thumbnails"]["backgrounds/night.png"]["backend"] == "blood-image"
PY
[[ -z $(find "$work/home" -type f) ]]
echo "PASS  Packaged installer, native PNG audit and uninstall with no compiler on PATH"
