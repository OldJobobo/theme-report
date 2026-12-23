#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$root"
export PYTHONDONTWRITEBYTECODE=1
python3 blood/tools/embed.py --check
bash blood/build.sh
if command -v qemu-x86_64 >/dev/null; then
  qemu-x86_64 -cpu Nehalem blood/bin/theme-report version
  qemu-x86_64 -cpu Nehalem blood/bin/theme-report decode-image fixtures/themes/minimal/backgrounds/night.png \
    | python3 -c 'import json, sys; assert len(json.load(sys.stdin)["samples"]) == 64'
fi
python3 tests/analyzer.py
if [[ -n "${OMARCHY_46_TEST_ROOT:-}" ]]; then
  python3 blood/tools/test_runtime.py --runtime "$OMARCHY_46_TEST_ROOT"
fi
python3 tests/tooling.py
python3 tests/download.py
if command -v quickshell >/dev/null; then
  (unset WAYLAND_DISPLAY DISPLAY; export QT_QPA_PLATFORM=offscreen PATH="/usr/bin:/bin:$PATH"; python3 tests/refresh.py)
fi
shellcheck scripts/*.sh blood/*.sh hooks/theme-report
if command -v qmllint >/dev/null && [[ -d /usr/share/omarchy/shell ]]; then
  mkdir -p .testbed
  lint_root=$(mktemp -d "$root/.testbed/lint.XXXXXX")
  trap 'rm -rf -- "$lint_root"' EXIT
  mkdir -p "$lint_root/qs"
  # Fresh repository-local reference copies; never write through old symlinks.
  cp -R /usr/share/omarchy/shell/Commons "$lint_root/qs/"
  cp -R /usr/share/omarchy/shell/Ui "$lint_root/qs/"
  qmllint -I "$lint_root" Main.qml ReportPanel.qml > .testbed/qmllint.log 2>&1 || { cat .testbed/qmllint.log; exit 1; }
  if command -v quickshell >/dev/null; then
    python3 tests/panel.py
  fi
else
  printf 'Native qmllint skipped: installed Omarchy/Qt tools unavailable. VM verification remains required.\n'
fi
printf 'All available checks passed.\n'
