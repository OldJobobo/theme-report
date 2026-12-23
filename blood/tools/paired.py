"""Shared, isolated fixtures for the two release analyzers. Python 3.10+."""

import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOOD = ROOT / "blood/bin/theme-report"
RUST = ROOT / ".build/blood-baseline/target/release/theme-report"
PROFILE = "quattro-shell-2026-v1"
REVIEWED = ROOT / ".build/pr-12743"
CURRENT = ["audit", "--current", "--format", "json"]


def path_audit(theme):
    return ["audit", str(theme), "--profile", PROFILE, "--format", "json", "--force"]


def fixture(base, source, background, runtime, name="demo"):
    """Both programs see the same paths, symlinks, file metadata and environment."""
    home = base / "home"
    current = home / ".local/state/omarchy/current"
    current.mkdir(parents=True)
    (current / "theme").symlink_to(source.resolve())
    (current / "theme.name").write_text(f"{name}\n")
    (current / "background").symlink_to(background.resolve())
    themes = home / ".config/omarchy/themes"
    themes.mkdir(parents=True)
    (themes / name).symlink_to(source.resolve())
    (home / ".config/omarchy/defaults").mkdir()
    (home / ".local/bin").mkdir()
    (base / "run").mkdir(mode=0o700)
    env = dict(
        os.environ,
        HOME=str(home),
        OMARCHY_PATH=str(runtime.resolve()),
        XDG_CACHE_HOME=str(base / "cache"),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_STATE_HOME=str(home / ".local/state"),
        XDG_RUNTIME_DIR=str(base / "run"),
        QT_QPA_PLATFORM="offscreen",
    )
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE"):
        env.pop(key, None)
    return env


def execute(exe, args, env, expected=0):
    command = [str(exe), *args]
    start = time.perf_counter_ns()
    proc = subprocess.run(command, check=False, env=env, capture_output=True, timeout=100)
    elapsed = time.perf_counter_ns() - start
    if proc.returncode != expected:
        raise RuntimeError(
            f"{exe} {args}: exit {proc.returncode}, expected {expected}: "
            f"{proc.stderr[:400]!r} {proc.stdout[:400]!r}"
        )
    return elapsed, proc.stdout


def read(exe, args, env):
    return json.loads(execute(exe, args, env)[1])


def differences(a, b, path="", stats=None):
    """Match every key and ordered element. Ignore only the wall clock and f64 noise."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            sub = path + "." + key
            if key not in a or key not in b:
                yield sub, a.get(key), b.get(key)
            elif key != "auditTimestamp":
                yield from differences(a[key], b[key], sub, stats)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield path + ".length", len(a), len(b)
        for i, (x, y) in enumerate(zip(a, b)):
            yield from differences(x, y, f"{path}[{i}]", stats)
    elif type(a) in (float, int) and type(b) in (float, int):
        delta = abs(a - b)
        if delta and (type(a) is float or type(b) is float) and delta <= 1e-9:
            if stats is not None:
                stats["max_tolerated_delta"] = max(delta, stats.get("max_tolerated_delta", 0))
        elif delta:
            yield path, a, b
    elif type(a) != type(b) or a != b:
        yield path, a, b


def comparable(value):
    """Exclude build identity only. Keep every measurement, verdict and sample."""
    if isinstance(value, list):
        return [comparable(item) for item in value]
    if isinstance(value, dict):
        values = {k: comparable(v) for k, v in value.items() if k not in ("analyzerVersion", "inputFingerprint")}
        if values.get("backend") in ("pinned-rust-image", "blood-image"):
            values["backend"] = "native-image"
        return values
    return value


def compare(a, b):
    diff = list(differences(comparable(a), comparable(b)))
    if diff:
        details = "\n".join(f"{p}: {str(x)[:140]} vs {str(y)[:140]}" for p, x, y in diff[:6])
        raise AssertionError(f"{len(diff)} differences\n{details}")
