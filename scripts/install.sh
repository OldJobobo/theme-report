#!/usr/bin/env bash
# Installs the Theme Report analyzer (and, outside a plugin-manager checkout, the widget).
# With no options it uses, in order: the binary bundled in a release archive, or
# the matching release from GitHub, verified against a source-pinned digest.
set -euo pipefail
root=$HOME
binary=""
build=false
dry=false
hook=false
skill=false
usage() {
  cat <<'USAGE'
Usage: install.sh [options]

  --with-hook     re-check the theme in the background after every theme switch
  --with-skill    install the theme-report agent skill for your coding agents
  --build         build the analyzer from source with Blood 0.0.19
  --binary FILE   install this analyzer binary
  --dry-run       show what would be installed, change nothing
  --root DIR      install into DIR instead of your home folder (for testing)
USAGE
}
while (($#)); do
  case "$1" in
    --root) root=${2:?}; shift 2;;
    --binary) binary=${2:?}; shift 2;;
    --build) build=true; shift;;
    --with-hook) hook=true; shift;;
    --with-skill) skill=true; shift;;
    --dry-run) dry=true; shift;;
    -h|--help) usage; exit 0;;
    *) usage >&2; exit 2;;
  esac
done
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
version=$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$repo/manifest.json" | head -n 1)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Cannot read the plugin version from $repo/manifest.json" >&2; exit 1; }
cleanup=()
trap 'rm -rf -- "${cleanup[@]}"' EXIT
matches() { [[ $("$1" version 2>/dev/null) == "theme-report $version "* ]]; }
download=false
if [[ -n $binary ]]; then
  :
elif $build; then
  [[ -f $repo/blood/package.blood ]] || { echo "Use a source checkout for --build or install the bundled binary." >&2; exit 1; }
  if $dry; then
    echo "Would compile Theme Report $version from source with Blood 0.0.19."
  else
    command -v blood >/dev/null || { echo "--build requires Blood 0.0.19. Omit --build to use the release binary." >&2; exit 1; }
    work=$(mktemp -d); cleanup+=("$work")
    # Keep the compiler store and build output outside the installed plugin.
    mkdir -p -- "$work/blood"
    cp -- "$repo/blood/"{package.lock,*.blood,build.sh} "$work/blood/"
    bash "$work/blood/build.sh"
    binary=$work/blood/bin/theme-report
  fi
elif [[ -f $repo/bin/theme-report ]]; then
  binary=$repo/bin/theme-report
else
  download=true
fi
if $download; then
  arch=$(uname -m)
  [[ $arch == x86_64 ]] || { echo "There is no prebuilt analyzer for $arch. See the source build instructions in docs/installation.md." >&2; exit 1; }
  command -v curl >/dev/null || { echo "Downloading the analyzer needs curl." >&2; exit 1; }
  name=theme-report-$version-linux-x86_64.tar.gz
  url=https://github.com/OldJobobo/theme-report/releases/download/v$version
  # Trust reviewed source, never a checksum downloaded alongside a mutable asset.
  # After publishing a new analyzer, verify its provenance and add its digest here
  # in a separate plugin commit. Until then, that version must use --build.
  case "$version:$arch" in
    0.10.0:x86_64)
      digest=976c525b0bf613a719dfed1b4cd7797288fbf9f79315266bd78f8684cf96aa06
      source_commit=e0a47186ac9dff1f76d7c7799481b478b72c0c5f
      ;;
    0.9.2:x86_64)
      digest=0dcc44c05f6a3b11e36a376b9fc04b73bdc791eedb9f6d39270f59f2953fe84a
      source_commit=95d946e53b744689298a7eb19d6e5e66fb4f3146
      ;;
    0.9.1:x86_64)
      digest=68ef45e65ea03bdc15da7c723df0ecd778e6859efd6def8274a78c49c6dbd531
      source_commit=3407b2670c63b24dafe4f215081ba14d490d6543
      ;;
    *) echo "No reviewed archive digest for $version on $arch. Use --build instead." >&2; exit 1;;
  esac
  if $dry; then
    echo "Would download $url/$name and verify source-pinned SHA-256 $digest (source $source_commit)"
  else
    work=$(mktemp -d); cleanup+=("$work")
    echo "Downloading theme-report $version..."
    curl -fsSL --proto '=https' --tlsv1.2 -o "$work/$name" "$url/$name" ||
      { echo "Could not download $url/$name" >&2; echo "To compile a source checkout, run bash $repo/scripts/install.sh --build" >&2; exit 1; }
    actual=$(sha256sum -- "$work/$name"); actual=${actual%% *}
    [[ $actual == "$digest" ]] || { echo "Source-pinned checksum mismatch for $name; nothing was installed." >&2; exit 1; }
    if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
      gh attestation verify "$work/$name" -R OldJobobo/theme-report \
        --source-digest "$source_commit" --source-ref "refs/tags/v$version" \
        --signer-workflow OldJobobo/theme-report/.github/workflows/release.yml >/dev/null ||
        { echo "GitHub could not confirm $name was built from $source_commit by this project's release workflow; nothing was installed." >&2; exit 1; }
      echo "Verified: source-pinned checksum and provenance for $source_commit match."
    else
      echo "Verified: source-pinned checksum matches. (With the gh CLI logged in, the installer also verifies the exact source commit and workflow.)"
    fi
    mkdir -- "$work/x"
    tar -xzf "$work/$name" -C "$work/x"
    binary=$work/x/theme-report-$version-linux-x86_64/bin/theme-report
  fi
fi
$dry || [[ -f $binary ]] || { echo "No analyzer binary at $binary" >&2; exit 1; }
root=$(realpath -m -- "$root")
[[ $root != *$'\n'* && $root != *$'\t'* ]] || { echo "Unsupported root name" >&2; exit 1; }
plugin=.config/omarchy/plugins/oldjobobo.theme-report
receipt="$root/$plugin/.theme-report-owned"
# Run from the plugin checkout that `omarchy plugin add` made, the plugin files are already
# in place and belong to git; install only the analyzer (and the opt-in extras).
checkout=false
[[ $(realpath -m -- "$root/$plugin") == "$repo" ]] && checkout=true
paths=(.local/bin/theme-report)
sources=("$binary")
if ! $checkout; then
  paths+=("$plugin/manifest.json" "$plugin/Main.qml" "$plugin/ReportPanel.qml")
  sources+=("$repo/manifest.json" "$repo/Main.qml" "$repo/ReportPanel.qml")
fi
hookrel=.config/omarchy/hooks/theme-set.d/theme-report
if $hook; then paths+=("$hookrel"); sources+=("$repo/hooks/theme-report"); fi
# The agent skill: one copy that prompts point at, plus one per agent skill folder
# that already exists (the folders Omarchy links its own skills into).
skillrels=(.local/share/theme-report/skills/theme-report/SKILL.md)
for dir in .agents/skills .claude/skills .codex/skills .pi/agent/skills .gemini/config/skills .hermes/skills; do
  skillrels+=("$dir/theme-report/SKILL.md")
done
if $skill; then
  for rel in "${skillrels[@]}"; do
    dir=${rel%/theme-report/SKILL.md}
    if [[ $rel != .local/share/* ]]; then
      [[ -d $root/$dir ]] || continue
      linked=false
      parent=$root/$dir
      while [[ $parent != "$root" && $parent != / ]]; do [[ ! -L $parent ]] || linked=true; parent=$(dirname -- "$parent"); done
      if $linked; then echo "Skipping linked skill folder: $root/$dir"; continue; fi
    fi
    paths+=("$rel"); sources+=("$repo/skills/theme-report/SKILL.md")
  done
fi
# Check every target and its parent chain before making any changes.
for rel in "${paths[@]}" "$plugin/.theme-report-owned"; do
  target="$root/$rel"
  parent=$target
  while [[ $parent != "$root" && $parent != / ]]; do
    [[ ! -L $parent ]] || { echo "Refusing symlink destination: $parent" >&2; exit 1; }
    parent=$(dirname -- "$parent")
  done
  if [[ -e $target && $target != "$receipt" ]]; then
    [[ -f $receipt ]] || { echo "Unowned destination: $target" >&2; exit 1; }
    actual=$(sha256sum -- "$target"); actual=${actual%% *}
    grep -Fqx -- "$actual"$'\t'"$rel" "$receipt" || { echo "Modified or unowned destination: $target" >&2; exit 1; }
  fi
  if $dry; then printf 'Would install: %s\n' "${target/#"$HOME"/\~}"; fi
done
if [[ -f $binary ]]; then
  "$binary" version >/dev/null 2>&1 || { echo "Cannot run $binary on this system (wrong architecture or damaged build)." >&2; exit 1; }
  matches "$binary" || echo "Note: $binary is not version $version; the widget may not match it."
fi
$dry && exit 0
updating=false
plugin_changed=false
[[ -f $receipt ]] && updating=true
mkdir -p -- "$(dirname -- "$receipt")"
tmp=$(mktemp -- "${receipt}.XXXXXX")
cleanup+=("$tmp")
# Own both the previous and the new content before copying anything, so an interrupted
# install can be re-run or uninstalled instead of reporting its own files as unowned.
if $updating; then cat -- "$receipt" > "$tmp"; fi
for i in "${!paths[@]}"; do
  h=$(sha256sum -- "${sources[$i]}"); printf '%s\t%s\n' "${h%% *}" "${paths[$i]}" >> "$tmp"
done
mv -- "$tmp" "$receipt"
tmp=$(mktemp -- "${receipt}.XXXXXX")
cleanup+=("$tmp")
# Keep ownership of installed optional files (hook, skill) during an update without their flag.
for old in "$hookrel" "${skillrels[@]}"; do
  grep -Fqx -- "$old" < <(printf '%s\n' "${paths[@]}") && continue
  [[ -f $root/$old ]] || continue
  h=$(sha256sum -- "$root/$old"); h=${h%% *}
  if grep -Fqx -- "$h"$'\t'"$old" "$receipt"; then printf '%s\t%s\n' "$h" "$old" >> "$tmp"; fi
done
for i in "${!paths[@]}"; do
  target="$root/${paths[$i]}"
  mkdir -p -- "$(dirname -- "$target")"
  mode=644
  [[ ${paths[$i]} == .local/bin/* || ${paths[$i]} == .config/omarchy/hooks/* ]] && mode=755
  # Identical files are left alone: replacing QML under a running shell can crash it.
  if cmp -s -- "${sources[$i]}" "$target"; then
    chmod "$mode" -- "$target"
  else
    install -m "$mode" -- "${sources[$i]}" "$target"
    [[ ${paths[$i]} == *.qml || ${paths[$i]} == */manifest.json ]] && plugin_changed=true
  fi
  h=$(sha256sum -- "$target"); h=${h%% *}
  printf '%s\t%s\n' "$h" "${paths[$i]}" >> "$tmp"
done
mv -- "$tmp" "$receipt"
echo "Installed theme-report $("$root/.local/bin/theme-report" version 2>/dev/null | cut -d' ' -f2)."
id=oldjobobo.theme-report
ask() {
  [[ -t 0 && -t 1 ]] || return 1
  local reply
  read -r -p "$1 [Y/n] " reply || return 1
  [[ -z $reply || $reply == [Yy]* ]]
}
# Only touch the running desktop when installing into this user's own home.
if [[ $root != "$(realpath -m -- "$HOME")" ]] || ! command -v omarchy >/dev/null; then
  if ! $checkout; then echo "Then: omarchy-shell shell rescanPlugins && omarchy plugin enable $id"; fi
  exit 0
fi
if $updating && $plugin_changed; then
  # Replacing QML under a running shell can crash Quickshell; load it with a clean restart.
  if ask "The widget changed. Restart the Omarchy shell now to load it?"; then
    omarchy restart shell
  else
    echo "Load the new widget later with: omarchy restart shell"
  fi
elif ! $checkout && ! $updating; then
  omarchy-shell shell rescanPlugins >/dev/null 2>&1 || true
fi
enabled=$(omarchy plugin list --json 2>/dev/null | jq -r --arg id "$id" '.[] | select(.id == $id) | .enabled' 2>/dev/null || true)
if [[ $enabled != true ]]; then
  if ask "Add the Theme Report badge to your bar now?"; then
    omarchy plugin enable "$id"
  else
    echo "Add the badge to your bar later with: omarchy plugin enable $id"
    exit 0
  fi
fi
echo "Done. Click the Theme Report badge in your bar to see your theme's report."
