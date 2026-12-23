"""Control a decoder deadline difference with the same five real FFmpeg frames.

Only the local test directory is changed. Run this separately from the benchmark.
"""

import argparse
import json
import shutil
import subprocess
import time
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from paired import BLOOD, REVIEWED, ROOT, RUST, compare, fixture, path_audit, read

# Keep the seek arguments and the entire conversion pipeline visible to the
# comparison. The unique path of each analyzer's private snapshot is immaterial.
SHIM = r"""#!/usr/bin/python3
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["-version"]:
    os.execv(os.environ["REAL_FFMPEG"], ["ffmpeg", "-version"])
t = args[args.index("-ss")+1]
args[args.index("-i")+1] = "SNAPSHOT"
with open(os.environ["TRACE"], "a") as log:
    print(json.dumps(args), file=log)
sys.stdout.buffer.write((pathlib.Path(__file__).parent / (t + ".rgb")).read_bytes())
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path, help="Local SDR MP4 or MOV with a regular frame rate")
    parser.add_argument("--rust", type=Path, default=RUST)
    args = parser.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("ffmpeg is required")
    with TemporaryDirectory(prefix="tr-replay-") as tmp:
        base = Path(tmp)
        theme = base / "sample"
        (theme / "backgrounds").mkdir(parents=True)
        for name in ["colors.toml", "shell.toml", "hyprland.lua"]:
            original = args.clip.parent.parent / name
            if original.is_file():
                shutil.copyfile(original, theme / name)
        if not (theme / "colors.toml").exists():
            shutil.copyfile(ROOT / "fixtures/themes/minimal/colors.toml", theme / "colors.toml")
        movie = theme / "backgrounds" / ("sample" + args.clip.suffix.lower())
        shutil.copyfile(args.clip, movie)
        common = [
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "mov",
            "-enable_drefs",
            "0",
            "-use_absolute_path",
            "0",
        ]
        metadata = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *common,
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=duration,avg_frame_rate:format=duration",
                    "-of",
                    "json",
                    movie,
                ],
                timeout=10,
            )
        )
        stream = metadata["streams"][0]
        duration = float(stream.get("duration") or metadata["format"]["duration"])
        last = max(0, duration - 1 / float(Fraction(stream["avg_frame_rate"])))
        expected = []
        for fraction in [0, 0.25, 0.5, 0.75, 0.95]:
            t = f"{min(duration * fraction, last):.6f}"
            command = [
                "-nostdin",
                "-v",
                "error",
                "-max_alloc",
                "268435456",
                "-threads",
                "1",
                *common,
                "-ss",
                t,
                "-i",
                str(movie),
                "-map",
                "0:v:0",
                "-an",
                "-sn",
                "-dn",
                "-frames:v",
                "1",
                "-filter_threads",
                "1",
                "-vf",
                "scale=160:90:force_original_aspect_ratio=increase:flags=neighbor,crop=160:90,format=rgb24",
                "-threads",
                "1",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ]
            start = time.perf_counter()
            pixels = subprocess.check_output([ffmpeg, *command], timeout=15)
            print(f"Seek {t}s decoded in {time.perf_counter() - start:.3f}s", flush=True)
            assert len(pixels) == 160 * 90 * 3
            (base / f"{t}.rgb").write_bytes(pixels)
            command[command.index("-i") + 1] = "SNAPSHOT"
            expected.append(command)
        shim = base / "ffmpeg"
        shim.write_text(SHIM)
        shim.chmod(0o700)
        env = fixture(base, theme, movie, REVIEWED)
        env.update(PATH=str(base) + ":" + env["PATH"], REAL_FFMPEG=ffmpeg)
        reports = []
        for i, exe in enumerate([args.rust, BLOOD]):
            trace = base / f"calls-{i}"
            env.update(TRACE=str(trace), XDG_CACHE_HOME=str(base / f"cache-{i}"))
            report = read(exe, path_audit(theme), env)
            assert [json.loads(line) for line in trace.read_text().splitlines()] == expected
            row = next(item for item in report["findings"] if item["ruleId"] == "validity.backgrounds")
            assert row["evidence"]["videos"][f"backgrounds/{movie.name}"]["frames"] == 5
            reports.append(report)
        compare(*reports)
        print("PASS  Identical frame commands and five-frame evidence, grading and all report fields")


if __name__ == "__main__":
    main()
