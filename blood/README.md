# Theme Report analyzer

The analyzer is a native Linux program written in Blood. The [release archive](https://github.com/OldJobobo/theme-report/releases/latest) includes the compiled x86_64 executable. Only people building it need the compiler. The bar and report panel are Quickshell QML and keep using the same JSON interface.

## Build and test

Install [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19), Clang 16 or later and LLD. Run these commands from the repository root.

```sh
bash blood/build.sh
blood/bin/theme-report version
blood/bin/theme-report audit fixtures/themes/minimal --profile quattro-shell-2026-v1
blood/bin/theme-report runtime
bash scripts/check.sh
```

`build.sh` fetches the locked Blood packages, checks and lints the analyzer, runs the tests in debug and release modes and builds `blood/bin/theme-report`. The build sets `BLOOD_CPU=generic` so the executable can also run on processors without AVX2. Set `BLOOD_OFFLINE=1` to use previously fetched packages. The two dependencies are Blood's `toml` and `image` packages. Their source commit and content hashes are recorded in `package.lock`.

The full checks also exercise the installer, report schema, image formats, EXIF orientation, decoder limits and cleanup. The [installation guide](../docs/installation.md) lists test dependencies. To include the Omarchy 4.6 compatibility tests, set `OMARCHY_46_TEST_ROOT` to the corresponding Omarchy source tree.

## Code map

- `main.blood` dispatches CLI commands. `state.blood` reads the panel's saved state, and `agent.blood` handles explicit agent requests.
- `capture.blood`, `io.blood` and `discovery.blood` take bounded snapshots. `cache.blood` and `fingerprint.blood` check whether a saved result is safe to reuse.
- `contract.blood` recognizes Omarchy behavior. `palette.blood` models color aliases, defaults and selection colors. `shell.blood`, `controls.blood`, `surfaces.blood` and `border.blood` model what the shell displays.
- `image.blood` and `raster.blood` inspect and sample PNG, JPEG and static WebP in a child process. `native.blood` calls Linux APIs through libc to enforce resource limits, deadlines and cancellation. Profiled or very large images can use ImageMagick. `video.blood` uses FFmpeg for video.
- `rules.blood` and `findings.blood` apply the rubric. `assets.blood` contains embedded resources. Regenerate it with `python3 blood/tools/embed.py` when its inputs change.

## Optional comparison with 0.9.2

The comparison tools take an existing 0.9.2 executable as a reference. They never build that version or include it in the new analyzer. Choose a reviewed Omarchy tree that both versions understand, such as commit `2237f1633c1ad848831b8c2f51b4245ab60f3d56`. These commands use isolated homes and caches.

```sh
export THEME_REPORT_REFERENCE=/path/to/theme-report-0.9.2-linux-x86_64/bin/theme-report
export OMARCHY_TEST_ROOT=/path/to/reviewed/omarchy
bash blood/verify.sh --no-panel
python3 blood/tools/benchmark.py --quick --rust "$THEME_REPORT_REFERENCE" \
  --runtime "$OMARCHY_TEST_ROOT" --themes /path/to/themes --example example-theme
```

Omit `--no-panel` to exercise a headless Sway and Quickshell session. The example theme needs `colors.toml`, `shell.toml` and at least one static wallpaper in `backgrounds/`. The full benchmark alternates program order and records timings, differences in report evidence and changes in grading separately. The two versions intentionally have different cache fingerprints. JPEG rounding may vary by a channel value. Keep local theme inventories and benchmark outputs out of release bundles.
