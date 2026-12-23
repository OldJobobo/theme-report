"""Black-box tests of the actual production executable. All writes are isolated."""
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "blood/bin/theme-report"
PROFILE = "quattro-shell-2026-v1"
MINIMAL = ROOT / "fixtures/themes/minimal"


def check(base):
    theme = base / "a theme with spaces"
    shutil.copytree(MINIMAL, theme)
    media = theme / "backgrounds/night.png"
    cache = base / "cache"
    cache.mkdir()
    env = dict(os.environ, HOME=str(base), XDG_CACHE_HOME=str(base / "xdg"))
    audit = [BIN, "audit", theme, "--profile", PROFILE, "--cache-dir", cache, "--format", "json"]

    def read(command, timeout=10):
        return json.loads(subprocess.check_output(command, env=env, timeout=timeout))

    def backgrounds():
        report = read(audit)
        assert len([f for f in report["findings"] if f["scored"]]) == 22
        return next(f for f in report["findings"] if f["ruleId"] == "validity.backgrounds")

    version = json.loads((ROOT / "manifest.json").read_text())["version"]
    assert read(audit)["analyzerVersion"] == version
    assert subprocess.check_output([BIN, "version"], text=True).strip().endswith(" · Blood")
    assert len(subprocess.check_output([BIN, "rules"], text=True).splitlines()) == 24
    assert subprocess.run([BIN, "audit"], capture_output=True).returncode == 2
    assert subprocess.run([BIN, "explain", "unknown"], capture_output=True).returncode == 2

    def decode(path):
        return read([BIN, "decode-image", path], timeout=5)

    # Independently transform the actual encoded data. All eight transforms
    # result in a 160 x 90 raster, so the expected grid needs no resampling.
    for fmt in ("PNG", "JPEG", "WEBP"):
        for orientation in range(1, 9):
            w, h = (160, 90) if orientation <= 4 else (90, 160)
            picture = Image.new("RGB", (w, h))
            picture.putdata([(x, y, (x + y) // 2) for y in range(h) for x in range(w)])
            exif = Image.Exif()
            exif[274] = orientation
            picture.save(media, format=fmt, exif=exif.tobytes(), quality=94, lossless=True)
            with Image.open(media) as encoded:
                expected = ImageOps.exif_transpose(encoded)
            assert expected.size == (160, 90)
            samples = decode(media)["samples"]
            assert len(samples) == 64
            for i, pixel in enumerate(samples):
                x = (2 * (i % 8) + 1) * 160 // 16
                y = (2 * (i // 8) + 1) * 90 // 16
                target = expected.getpixel((x, y))
                actual = tuple(round(v * 255) for v in pixel)
                error = max(abs(a - b) for a, b in zip(actual, target, strict=True))
                assert error <= (2 if fmt == "JPEG" else 0), (fmt, orientation, i, target, actual)
        picture.save(media, format=fmt, icc_profile=(ROOT / "profiles/srgb.icc").read_bytes())
        assert "ICC profile" in decode(media)["error"]
    print("PASS  Blood PNG, JPEG, WebP, 24 EXIF cases and embedded profile routing")

    for fixture in ("animated.png", "transparent.png", "gamma.png", "oversized.png"):
        shutil.copyfile(ROOT / "fixtures/images" / fixture, media)
        f = backgrounds()
        assert f["severity"] == "unassessed" and f["pointsLost"] == 0, (fixture, f)
    media.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x10\x00IHDRxxxx")
    assert backgrounds()["severity"] == "failure"
    media.unlink()
    os.mkfifo(media)
    assert "regular file" in decode(media)["error"]
    assert backgrounds()["severity"] == "unassessed"
    media.unlink()
    media.symlink_to(MINIMAL / "backgrounds/night.png")
    assert backgrounds()["severity"] == "unassessed"
    media.unlink()
    shutil.copyfile(MINIMAL / "backgrounds/night.png", media)
    small = read(audit)
    with media.open("ab") as f:
        f.truncate(16 * 1024 * 1024 + 1024)
    padded = read(audit)
    assert padded["inputFingerprint"] != small["inputFingerprint"]
    assert padded["score"] == small["score"] and padded["state"] == "ready"
    item = padded["findings"][3]["evidence"]["thumbnails"]["backgrounds/night.png"]
    assert item["backend"] == "blood-image" and item["sourceBytes"] == media.stat().st_size
    assert len(item["sampleColors"]) == 64 and not list(cache.glob("run-*"))
    print("PASS  Malformed, unsupported, escaped and padded images, FIFO safety and disk snapshots")

    # A real delayed child synchronizes cancellation without a timing guess.
    shutil.copyfile(MINIMAL / "backgrounds/night.png", media)
    video = theme / "backgrounds/movie.mp4"
    video.write_bytes(b"fixture")
    tools = base / "tools"
    tools.mkdir()
    probe = tools / "ffprobe"
    probe.write_text('#!/bin/sh\nif [ "$1" = -version ]; then echo probe; exit; fi\n'
                     'echo $$ > "$HOME/pid"\nexec /usr/bin/sleep 15\n')
    probe.chmod(0o755)
    env["PATH"] = str(tools) + ":/usr/bin:/bin"
    current = cache / "current.json"
    current.write_text("last good report")
    marker = base / "pid"
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        marker.unlink(missing_ok=True)
        with subprocess.Popen(audit, env=env, stdout=subprocess.PIPE) as proc:
            try:
                end = time.monotonic() + 5
                while time.monotonic() < end and not (marker.exists() and marker.stat().st_size):
                    time.sleep(0.01)
                child = int(marker.read_text())
                assert (cache / f"run-{proc.pid}").is_dir()
                proc.send_signal(sig)
                assert proc.wait(timeout=3) in (-sig, 128 + sig)
            finally:
                if proc.poll() is None:
                    proc.kill()
        assert not (Path("/proc") / str(child)).exists()
        assert current.read_text() == "last good report" and not list(cache.glob("run-*"))
    started = time.monotonic()
    f = backgrounds()
    assert f["severity"] == "unassessed" and "deadline" in str(f["evidence"])
    assert time.monotonic() - started < 7 and not list(cache.glob("run-*"))
    print("PASS  HUP, INT, TERM, decoder deadline, process reaping, scratch cleanup and previous report")


with tempfile.TemporaryDirectory(prefix="theme-report-") as directory:
    check(Path(directory))
