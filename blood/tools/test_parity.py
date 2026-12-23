"""Cross-read caches and exercise the actual CLI, QML and inert handoff commands."""

import argparse
import difflib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from paired import BLOOD, CURRENT, REVIEWED, ROOT, RUST, compare, execute, fixture, read


def panel(base, env, runtime):
    (base / "qs").mkdir()
    for name in ("Ui", "Commons"):
        shutil.copytree(runtime / "shell" / name, base / name)
        (base / "qs" / name).symlink_to("../" + name)
    plugin = base / "plugin"
    plugin.mkdir()
    for name in ("manifest.json", "Main.qml", "ReportPanel.qml"):
        shutil.copyfile(ROOT / name, plugin / name)
    shutil.copyfile(Path(__file__).with_name("panel.qml"), base / "shell.qml")
    (base / "home/.local/bin/theme-report").symlink_to(BLOOD)
    config = base / "sway.conf"
    config.write_text("output * resolution 1280x800\n")
    isolated = dict(
        env,
        WLR_BACKENDS="headless",
        WLR_RENDERER="pixman",
        WLR_HEADLESS_OUTPUTS="1",
        WLR_LIBINPUT_NO_DEVICES="1",
    )
    isolated.pop("SWAYSOCK", None)
    with (
        (base / "sway.log").open("w") as log,
        subprocess.Popen(
            ["sway", "-c", config], env=isolated, cwd=base, stdout=log, stderr=log
        ) as compositor,
    ):
        try:
            deadline = time.monotonic() + 5
            while True:
                sockets = [p for p in (base / "run").glob("wayland-*") if p.is_socket()]
                if sockets:
                    break
                if compositor.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError((base / "sway.log").read_text()[-1500:])
                time.sleep(0.02)
            child = dict(
                isolated,
                WAYLAND_DISPLAY=sockets[0].name,
                QT_QPA_PLATFORM="wayland",
                QT_QUICK_BACKEND="software",
            )
            run = subprocess.run(
                ["quickshell", "-p", str(base)],
                check=False,
                env=child,
                cwd=base,
                capture_output=True,
                text=True,
                timeout=15,
            )
        finally:
            compositor.terminate()
            try:
                compositor.wait(timeout=2)
            except subprocess.TimeoutExpired:
                compositor.kill()
    output = run.stdout + run.stderr
    if run.returncode or "PASS real analyzer" not in output or "FAIL" in output:
        raise AssertionError(output[-3000:])
    print("PASS  Offscreen Quickshell with the existing panel and Blood executable")


def command_surface(base, env, rust):
    def matching(args):
        before, after = (execute(exe, args, env)[1] for exe in (rust, BLOOD))
        if args in (["--version"], ["version"]):
            version = json.loads((ROOT / "manifest.json").read_text())["version"]
            assert before.split()[1] == b"0.9.2"
            before = before.replace(b"theme-report 0.9.2", f"theme-report {version}".encode())
            if args == ["version"]:
                before = before.rstrip(b"\n") + " · Blood\n".encode()
        if args[0] == "runtime":
            # Blood now fingerprints just the selection dependencies. Verify
            # both exact digests and keep comparing every other byte.
            before = before.replace(
                b"selection-fallbacks  8a560bf5171211b9de07951e689cb349a50bb925aa502128ee12739069c9b17c",
                b"selection-fallbacks  23d48b0863b6e227332b94877c7755380aa0b80164044cfbcdf2afe2239727e4",
            )
        if "--help" in args:
            # Clap pads even blank option descriptions. The port omits only
            # trailing spaces, so keep indentation and all text significant.
            before = b"\n".join(line.rstrip(b" ") for line in before.split(b"\n"))
            after = b"\n".join(line.rstrip(b" ") for line in after.split(b"\n"))
        if before != after:
            raise AssertionError(f"Different standard output for {args}")
        return before

    for args in [["--version"], ["version"], ["--help"], ["runtime"], ["audit", "--current"]]:
        matching(args)
    rules = matching(["rules"]).decode().splitlines()
    assert len(rules) == 24
    for row in rules:
        matching(["explain", row.split()[0]])
    for cmd in ("audit", "explain", "agent", "prompt", "rules", "state", "runtime", "version"):
        matching([cmd, "--help"])
    for args in (
        ["audit"],
        ["audit", "--current", "/path"],
        ["audit", "/path"],
        ["audit", "--current", "--format", "unknown"],
        ["explain", "unknown"],
    ):
        for exe in (rust, BLOOD):
            execute(exe, args, env, expected=2)

    # Vary only the behavior being verified in an isolated runtime fixture.
    runtime = Path(env["OMARCHY_PATH"])
    fixture_root = base / "contract"
    for name in [
        "shell/Commons/Color.qml",
        "shell/Commons/ShellColor.qml",
        "shell/Commons/Style.qml",
        "shell/Commons/BorderGeometry.js",
        "default/themed/shell.toml.tpl",
        "bin/omarchy-theme-color",
    ]:
        if (runtime / name).is_file():
            (fixture_root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(runtime / name, fixture_root / name)
    color = fixture_root / "shell/Commons/ShellColor.qml"
    if not color.exists():
        color = color.with_name("Color.qml")
    arguments = ["--omarchy-root", str(fixture_root)]
    for expected in ("compatible", "partial", "unsupported"):
        if expected == "compatible":
            color.write_text(color.read_text() + "\n// Unrelated comment\n")
        elif expected == "partial":
            (fixture_root / "bin/omarchy-theme-color").write_text("# unknown defaults\n")
        else:
            color.write_text("// unknown palette implementation\n")
        matching(["runtime", *arguments])
        a, b = (read(exe, [*CURRENT, "--force", *arguments], env) for exe in (rust, BLOOD))
        compare(a, b)
        assert a["runtimeContract"]["status"] == expected
        if expected == "unsupported":
            assert a["state"] == "not-graded" and a["grade"] is None
    print("PASS  Help, rules, 24 explanations, CLI errors and compatible, partial and unsupported runtimes")


def check_caches(base, env, rust):
    cache = base / "cache/theme-report"
    current = cache / "current.json"
    manifest = cache / "current.manifest"
    audits = []
    for writer, reader in [(rust, BLOOD), (BLOOD, rust)]:
        report = read(writer, CURRENT + ["--force"], env)
        assert report["grade"] == "A" and report["state"] == "ready"
        assert report["runtimeContract"]["status"] == "reviewed"
        audits.append(report)

        for path in (current, manifest):
            assert path.stat().st_mode & 0o077 == 0
        # Versions have different fingerprints. A new engine must replace
        # the other version's cache once and then hit its own cache.
        migrated = read(reader, CURRENT, env)
        compare(report, migrated)
        assert migrated["analyzerVersion"] != report["analyzerVersion"]
        assert migrated["inputFingerprint"] != report["inputFingerprint"]
        assert json.loads(manifest.read_bytes())["inputFingerprint"] == migrated["inputFingerprint"]
        before = [p.stat().st_mtime_ns for p in (current, manifest)]
        assert read(reader, CURRENT, env) == migrated
        compare(read(writer, ["state"], env), read(reader, ["state"], env))
        assert before == [p.stat().st_mtime_ns for p in (current, manifest)]
    compare(*audits)
    read(BLOOD, CURRENT, env)
    for corruption in ("grade", "score", "category", "duplicate", "unscored", "budget", "truncated"):
        saved = json.loads(current.read_bytes())
        if corruption == "grade":
            saved["grade"] = "F"
        elif corruption == "score":
            saved["score"] = 0
        elif corruption == "category":
            saved["categories"][0]["grade"] = "D"
        elif corruption == "duplicate":
            saved["findings"][-1] = saved["findings"][0]
        elif corruption == "unscored":
            saved["findings"][-1]["scored"] = False
        elif corruption == "budget":
            saved["findings"][-1]["budget"] = 0
        current.write_text("{" if corruption == "truncated" else json.dumps(saved))
        compare(audits[0], read(BLOOD, CURRENT, env))
        compare(audits[0], json.loads(current.read_bytes()))
    assert not list(cache.glob("run-*"))
    # Force simultaneous requests for the same cache and verify atomic publication.
    with subprocess.Popen([rust, *CURRENT, "--force"], env=env, stdout=subprocess.PIPE) as proc:
        compare(audits[0], read(BLOOD, CURRENT + ["--force"], env))
        data, _ = proc.communicate(timeout=10)
        assert proc.returncode == 0
        compare(audits[0], json.loads(data))
    compare(audits[0], json.loads(current.read_bytes()))
    print("PASS  Cross-version cache migration and hits, validation, private permissions, concurrent writers")
    return audits[0]


def normalized(text):
    return re.sub(r"/\d+-(fix|review|measure|explain)\.json", r"/STAMP-\1.json", text)


def wait_for(file):
    deadline = time.monotonic() + 3
    while not file.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert file.exists(), file


def cancellation(base, env, source):
    cache = base / "cache/theme-report"
    saved = (cache / "current.json").read_bytes()
    # Synchronize against an in-flight decoder, not an assumed startup delay.
    media = source / "backgrounds/probe.mp4"
    media.write_bytes(b"video fixture")
    decoder = base / "home/.local/bin/ffprobe"
    decoder.write_text(
        '#!/bin/sh\nif [ "$1" = "-version" ]; then echo probe; exit; fi\n'
        'echo $$ > "$HOME/decoder-pid"\nexec /usr/bin/sleep 8\n'
    )
    decoder.chmod(0o700)
    isolated = dict(env, PATH=str(decoder.parent) + ":/usr/bin")
    marker = base / "home/decoder-pid"
    with subprocess.Popen([BLOOD, *CURRENT, "--force"], env=isolated, stdout=subprocess.PIPE) as proc:
        try:
            wait_for(marker)
            child = int(marker.read_text())
            assert (cache / f"run-{proc.pid}").is_dir()
        finally:
            proc.terminate()
            proc.wait(timeout=3)
        assert proc.returncode in (-15, 143)
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            if Path(f"/proc/{child}/stat").read_text().split()[2] == "Z":
                break
        except FileNotFoundError:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("Decoder survived cancellation")
    assert not list(cache.glob("run-*")) and (cache / "current.json").read_bytes() == saved
    media.unlink()
    decoder.unlink()
    print("PASS  Cancellation stops an active decoder, removes its snapshot and retains the last report")


def handoffs(base, env, rust, source, original):
    (source / ".git").mkdir()
    (source / "colors.toml").write_text('background="#141414"\nforeground="#171717"\n')
    actual = read(BLOOD, CURRENT, env)
    assert actual["grade"] == "F" and actual["inputFingerprint"] != original["inputFingerprint"]
    compare(actual, read(rust, CURRENT + ["--force"], env))
    fake = base / "shims"
    fake.mkdir()
    # No system PATH, no display and no session bus. Nothing leaves this test.
    for name, body in {
        "omarchy-agent": 'printf "%s\\n" "$@" > "$HOME/picked"',
        "omarchy-launch-tui": 'printf "%s\\0" "$@" > "$HOME/args"; : > "$HOME/done"',
        "wl-copy": '/usr/bin/cat > "$HOME/copied"',
    }.items():
        exe = fake / name
        exe.write_text("#!/bin/sh\n" + body + "\n")
        exe.chmod(0o700)
    env = dict(env, PATH=str(fake))
    cache = base / "cache/theme-report"
    home = base / "home"
    prompts = {}
    for kind in ("fix", "review", "measure", "explain"):
        outputs = [normalized(execute(exe, ["prompt", kind], env)[1].decode()) for exe in (rust, BLOOD)]
        if outputs[0] != outputs[1]:
            raise AssertionError("\n".join(difflib.unified_diff(*[x.splitlines() for x in outputs])))
        prompts[kind] = outputs[0]
    assert execute(BLOOD, ["agent", "fix", "--copy"], env)[1] == b"copied\n"
    assert normalized((home / "copied").read_text()) == prompts["fix"]
    assert execute(BLOOD, ["agent", "fix", "--window"], env)[1] == b"no-agent\n"
    wait_for(home / "picked")
    assert (home / "picked").read_text().strip() == "--pick"
    (home / ".config/omarchy/defaults/agent").write_text("test-agent\n")
    reviews = cache / "reviews"
    reviews.mkdir(exist_ok=True)
    (reviews / "demo.md").write_text("earlier review")
    assert execute(BLOOD, ["agent", "review", "--window"], env)[1] == b"launched\n"
    wait_for(home / "done")
    args = (home / "args").read_bytes().rstrip(b"\0").decode().split("\0")
    assert args[-2] == str(source) and normalized(args[-1]) == prompts["review"]
    assert (reviews / "demo.previous.md").read_text() == "earlier review"
    assert json.loads((reviews / "demo.json").read_bytes())["agent"] == "test-agent"
    assert len(list((cache / "handoff").glob("*.json"))) <= 10
    (home / ".local/state/omarchy/current/theme.name").write_text("changed\n")
    execute(BLOOD, ["agent", "fix", "--window"], env, expected=1)
    print(
        "PASS  Input invalidation, all four prompt texts, stub clipboard, picker, launcher and stale refusal"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", type=Path, default=RUST)
    parser.add_argument("--runtime", type=Path, default=REVIEWED)
    parser.add_argument("--no-panel", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tr-") as tmp:
        base = Path(tmp)
        source = base / "theme with spaces"
        shutil.copytree(ROOT / "fixtures/themes/minimal", source)
        env = fixture(base, source, source / "backgrounds/night.png", args.runtime)
        if not args.no_panel:
            panel(base, env, args.runtime)
        command_surface(base, env, args.rust)
        original = check_caches(base, env, args.rust)
        cancellation(base, env, source)
        handoffs(base, env, args.rust, source, original)


if __name__ == "__main__":
    main()
