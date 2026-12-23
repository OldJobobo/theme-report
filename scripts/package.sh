#!/usr/bin/env bash
# Package only the native Blood executable, widget, documentation and notices.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$root"
export SOURCE_DATE_EPOCH=0 LC_ALL=C
version=$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' manifest.json | head -n 1)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 1
name="theme-report-$version-linux-$(uname -m)"
mkdir -p dist .testbed
work=$(mktemp -d "$root/.testbed/package.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
# Always start from a fresh Blood store, including on a developer machine.
mkdir -p "$work/blood"
cp -- blood/{package.lock,*.blood,build.sh} "$work/blood/"
bash "$work/blood/build.sh"
binary="$work/blood/bin/theme-report"
[[ $("$binary" --version) == "theme-report $version" ]]
[[ $("$binary" version) == *" · Blood" ]]
grep -Fqx "    version: \"$version\"" blood/package.blood
# A release must never need the developer's compiler installation or a
# project-local shared library, or contain paths to the build tree.
if readelf -d "$binary" | grep -E 'RPATH|RUNPATH|NEEDED' | grep -Ev 'Shared library: \[lib(c|m|dl|pthread|gcc_s)\.so\.[0-9]+\]'; then
  echo "Unexpected dynamic dependency in release executable" >&2
  exit 1
fi
if grep -aFq -- "$root/" "$binary"; then
  echo "A build path leaked into the release executable" >&2
  exit 1
fi
bundle="$work/$name"
mkdir -p "$bundle"/{bin,scripts,docs,licenses/blood}
install -m 755 "$binary" "$bundle/bin/theme-report"
cp scripts/{install,uninstall}.sh "$bundle/scripts/"
cp -R hooks rules schema skills "$bundle/"
find docs -maxdepth 1 -type f -exec cp -t "$bundle/docs/" {} +
cp manifest.json Main.qml ReportPanel.qml preview.png LICENSE README.md CHANGELOG.md "$bundle/"
toolchain=$(dirname "$(readlink -f "$(command -v blood)")")
cp "$toolchain"/{LICENSE,THIRD-PARTY-NOTICES.md,UNICODE-LICENSE.txt} "$bundle/licenses/blood/"
cp blood/package.lock "$bundle/licenses/blood/"
cat > "$bundle/RELEASE.txt" <<'INSTRUCTIONS'
Run bash scripts/install.sh from this directory to install the widget and
prebuilt analyzer. Add --dry-run to preview or --with-hook and --with-skill
for the optional theme switch hook and agent skill. No compiler is needed.

If Omarchy manages the plugin checkout, run scripts/install.sh from that
checkout with --binary /path/to/this/archive/bin/theme-report instead.
INSTRUCTIONS
commit=$(git rev-parse HEAD 2>/dev/null || echo unknown)
if [[ -n $(git status --porcelain --untracked-files=no 2>/dev/null) ]]; then commit="$commit (modified)"; fi
{
  printf 'Source: https://github.com/OldJobobo/theme-report\nCommit: %s\n' "$commit"
  printf 'Built with: bash scripts/package.sh\n'
  blood --version
  printf 'CPU target: generic\n'
  "${BLOOD_CC:-clang}" --version | sed -n '1p'
  (cd "$bundle" && sha256sum bin/theme-report licenses/blood/package.lock)
} > "$bundle/BUILDINFO.txt"
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --mode=u+rwX,go+rX,go-w -cf - -C "$work" "$name" \
    | gzip -n -9 > "$work/$name.tar.gz"
mv "$work/$name.tar.gz" "dist/$name.tar.gz"
(cd dist && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
printf 'Created dist/%s.tar.gz\n' "$name"
