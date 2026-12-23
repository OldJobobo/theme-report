"""Exercise the Omarchy 4.6 loader, upgrade and pause boundaries in an isolated home."""

import argparse
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from paired import BLOOD, CURRENT, ROOT, fixture, read


def check(base, runtime, previous):
    theme = base / "demo"
    shutil.copytree(ROOT / "fixtures/themes/minimal", theme)
    local = base / "omarchy"
    for name in (
        "shell/Commons/Color.qml",
        "shell/Commons/Style.qml",
        "shell/Commons/BorderGeometry.js",
        "default/themed/shell.toml.tpl",
        "bin/omarchy-theme-color",
    ):
        (local / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(runtime / name, local / name)
    env = fixture(base, theme, theme / "backgrounds/night.png", local)
    color = local / "shell/Commons/Color.qml"
    terminal = local / "bin/omarchy-theme-color"
    qml, script = color.read_text(), terminal.read_text()
    cache = base / "cache/theme-report/current.json"

    def audit(status, paused=()):
        report = read(BLOOD, CURRENT, env)
        assert report["runtimeContract"]["status"] == status, report["runtimeContract"]
        checks = {f["ruleId"]: f for f in report["findings"] if f["scored"]}
        assert len(checks) == 22
        skipped = {k for k, f in checks.items() if f["assessmentStatus"] == "unassessed"}
        assert skipped == (set(checks) if status == "unsupported" else set(paused)), skipped
        if status == "unsupported":
            assert report["grade"] is None and report["state"] == "not-graded"
        elif status == "compatible":
            assert report["state"] == "ready" and report["grade"] == "A"
        return report

    if previous:
        old = read(previous, CURRENT + ["--force"], env)
        assert old["runtimeContract"]["status"] == "unsupported"
    good = audit("compatible")
    if previous:
        assert old["analyzerVersion"] != good["analyzerVersion"]
        assert old["inputFingerprint"] != good["inputFingerprint"]
        print("PASS  Upgraded a paused report from the previous release without --force")
    saved = cache.stat().st_mtime_ns
    assert audit("compatible") == good and cache.stat().st_mtime_ns == saved
    print("PASS  Reused a verified 4.6 report without rewriting its cache")

    terminal.write_text(script + "\n[[ -d $COLORS_DIR ]] || return 1\n")
    audit("compatible")
    for before, after in (
        ('THEME_COLORS[selection_foreground]="${THEME_COLORS[bright_foreground]}"',
         'THEME_COLORS[selection_foreground]="${THEME_COLORS[foreground]}"'),
        ("[bright_foreground]=bright_fg", "[bright_foreground]=fg"),
        ('THEME_COLORS[$key]="$value"', 'THEME_COLORS[$key]="changed"'),
    ):
        assert before in script
        terminal.write_text(script.replace(before, after))
        audit("partial", ("readability.selection", "semantic.selection"))
    terminal.write_text(script)
    for before, after in (
        ('urgent: "#a55555"', 'urgent: "#ff0000"'),
        ("named.accent || named.color4", "named.color4 || named.accent"),
    ):
        assert before in qml
        color.write_text(qml.replace(before, after))
        audit("unsupported")
    color.write_text(qml)
    audit("compatible")
    print("PASS  Unrelated guards ignored, changed terminal inputs pause two checks, unknown palettes pause all 22")

    # Legitimate TOML with an unsupported color and no red must still fail
    # validity, even though the shell resets the affected roles to defaults.
    (theme / "colors.toml").write_text("background='#112233'\nforeground='#ffffff'\naccent='#ff1122ee'\n")
    report = read(BLOOD, CURRENT, env)
    checks = {f["ruleId"]: f for f in report["findings"]}
    assert checks["validity.palette"]["severity"] == "pass"
    assert checks["validity.roles"]["severity"] == "failure"
    assert checks["validity.roles"]["evidence"]["runtimeDefaults"] == {"urgent": "#a55555", "accent": "#cacccc"}
    assert checks["semantic.accent"]["assessmentStatus"] == "unassessed"
    assert "validity.roles" in report["capReasons"]
    print("PASS  Shell defaults are disclosed without hiding missing roles or deducting contrast twice")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path(os.getenv("OMARCHY_PATH") or "/usr/share/omarchy"))
    parser.add_argument("--previous", type=Path, help="Optional previous release for an upgrade comparison")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tr-46-") as tmp:
        check(Path(tmp), args.runtime, args.previous)
