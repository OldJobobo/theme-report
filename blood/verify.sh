#!/usr/bin/env bash
# Optional comparison with a separately installed historical executable.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
runtime="${OMARCHY_TEST_ROOT:-$root/.build/pr-12743}"
previous="${THEME_REPORT_REFERENCE:-$root/.build/blood-baseline/target/release/theme-report}"
[[ -x $previous ]] || { echo 'Set THEME_REPORT_REFERENCE to the 0.9.2 comparison executable.' >&2; exit 1; }
[[ -d $runtime/shell ]] || { echo 'Set OMARCHY_TEST_ROOT to the reviewed Omarchy tree.' >&2; exit 1; }
bash "$root/blood/build.sh"
python3 "$root/blood/tools/test_parity.py" --runtime "$runtime" --rust "$previous" "$@"
if [[ -n "${OMARCHY_46_TEST_ROOT:-}" ]]; then
    python3 "$root/blood/tools/test_runtime.py" --runtime "$OMARCHY_46_TEST_ROOT" --previous "$previous"
fi
