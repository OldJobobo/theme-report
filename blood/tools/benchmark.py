"""Paired wall-clock timings and full JSON comparisons of both release builds."""

import argparse
import hashlib
import json
import math
import platform
import random
import shutil
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from paired import (
    BLOOD,
    CURRENT,
    REVIEWED,
    ROOT,
    RUST,
    comparable,
    differences,
    execute,
    fixture,
    path_audit,
)

WORK = ROOT / ".build/blood-bench"
SEED = 20261223
ENGINES = ("rust", "blood")


def summary(pairs):
    rows = {}
    for name in ENGINES:
        values = sorted(pair[name] / 1e6 for pair in pairs)
        rows[name] = {
            "median_ms": median(values),
            "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
            "sum_seconds": sum(values) / 1000,
        }
    rows["pairs"] = len(pairs)
    rows["blood_faster"] = sum(p["blood"] < p["rust"] for p in pairs)
    for label in ("median_ms", "sum_seconds"):
        rows[label + "_change_pct"] = (rows["blood"][label] / rows["rust"][label] - 1) * 100
    return rows


def timed_pair(executables, env, args, reverse, stats):
    times, data = {}, {}
    order = ENGINES[::-1] if reverse else ENGINES
    for name in order:
        times[name], data[name] = execute(executables[name], args, env[name])
    # Do all parsing, validation, diagnostics and bookkeeping outside the timers.
    a, b = (json.loads(data[name]) for name in ENGINES)
    diff = list(differences(comparable(a), comparable(b), stats=stats))
    score_diff = list(
        differences(
            [a.get(k) for k in ("grade", "state", "score", "categories", "capReasons")],
            [b.get(k) for k in ("grade", "state", "score", "categories", "capReasons")],
        )
    )
    if a.get("analyzerVersion") == b.get("analyzerVersion") and a.get("inputFingerprint") != b.get("inputFingerprint"):
        raise ValueError(f"Inputs changed between runs of {args}")
    if a.get("state") == "error" or b.get("state") == "error":
        raise ValueError(f"Operational failure for {args}")
    detail = {"first": order[0], **times}
    if diff:
        detail["different_fields"] = [x[0] for x in diff]
        detail["scores_differ"] = bool(score_diff)
        print(
            f"  differences for {args[:2]}: {len(diff)} fields, score differences: {bool(score_diff)}",
            flush=True,
        )
        for path, left, right in diff[:3]:
            print(f"    {path}: {str(left)[:140]} vs {str(right)[:140]}", flush=True)
    deadlines = [data[name].count(b"deadline") for name in ENGINES]
    if any(deadlines):
        detail["deadline_mentions"] = deadlines
    return detail, a


def current_inputs(theme):
    return sorted(p for p in (theme / "backgrounds").glob("*") if p.is_file())


def cache_state(env):
    return [
        tuple(
            (p.stat().st_mtime_ns, p.stat().st_ino)
            for p in (
                Path(e["XDG_CACHE_HOME"]) / "theme-report" / name
                for name in ("current.json", "current.manifest")
            )
        )
        for e in env.values()
    ]


def focused(base, executables, env, example, result, quick):
    plain = base / "palette"
    plain.mkdir()
    for name in ["colors.toml", "shell.toml"]:
        shutil.copyfile(example / name, plain / name)
    stats = result["parity"]
    warm, data = timed_pair(executables, env, CURRENT + ["--force"], False, stats)
    if (
        warm.get("scores_differ")
        or data["runtimeContract"]["status"] != "reviewed"
        or data["grade"] is None
    ):
        raise RuntimeError("A matching graded audit needs a reviewed Omarchy runtime for --runtime")
    result["example"] = {
        "name": example.name,
        "grade": data["grade"],
        "score": data["score"],
        "state": data["state"],
        "files": len(current_inputs(example)),
    }
    # Equal numbers of AB and BA pairs for each workload. Warm-ups are not retained.
    for label, command, count, warmups in [
        ("state", ["state"], 200, 10),
        ("cached", CURRENT, 160, 8),
        ("palette_shell", path_audit(plain), 120, 6),
        ("tiny_png", path_audit(ROOT / "fixtures/themes/minimal"), 60, 4),
        ("release_audit", path_audit(example), 16, 2),
        ("force_current", CURRENT + ["--force"], 16, 2),
    ]:
        if quick:
            count, warmups = 2, 0
        before = cache_state(env)
        pairs = []
        for index in range(-warmups, count):
            timing, report = timed_pair(executables, env, command, index % 2, stats)
            if timing.get("scores_differ"):
                raise AssertionError(label)
            if label == "state":
                report = report["report"]
            if not report.get("inputFingerprint") or not report["findings"]:
                raise AssertionError("Missing audit data")
            if index >= 0:
                pairs.append(timing)
        if label != "force_current" and before != cache_state(env):
            raise AssertionError("Cache was unexpectedly rewritten")
        results = summary(pairs)
        result["focused"][label] = {"summary": results, "warmup_pairs": warmups, "samples_ns": pairs}
        print(
            f"{label:16s} {count:>3} pairs   {results['rust']['median_ms']:.3f} ms -> "
            f"{results['blood']['median_ms']:.3f} ms   {results['median_ms_change_pct']:+.1f}%",
            flush=True,
        )


def portfolio(executables, env, themes, passes, result, save):
    portfolio = result["portfolio"]
    suffixes = Counter()
    video = set()
    size = 0
    for i, theme in enumerate(themes):
        for path in current_inputs(theme):
            ext = path.suffix.lower()
            suffixes[ext] += 1
            size += path.stat().st_size
            if ext in {".mov", ".mp4", ".webm", ".mkv", ".m4v"}:
                video.add(i)
    inventory = {
        "themes": len(themes),
        "video_themes": sorted(video),
        "background_files": dict(suffixes),
        "background_bytes": size,
    }
    if "themes" in portfolio and any(portfolio[k] != v for k, v in inventory.items()):
        raise RuntimeError("Theme inventory changed since the saved run")
    portfolio.update(inventory)
    print(
        f"{len(themes)} themes, {sum(suffixes.values())} backgrounds, {len(video)} with video", flush=True
    )
    previous = {}
    for run in range(len(portfolio["passes"]), passes):
        order = list(range(len(themes)))
        random.Random(SEED + run).shuffle(order)
        partial = portfolio.get("pending", {})
        samples = partial.get("samples_ns", [])
        if [p["index"] for p in samples] != order[: len(samples)]:
            raise RuntimeError("Saved pairs do not match the expected pass order")
        grades, states = Counter(partial.get("grades_rust", {})), Counter(partial.get("states_rust", {}))
        previous.update({int(k): v for k, v in partial.get("fingerprints", {}).items()})
        for n, i in enumerate(order[len(samples) :], len(samples) + 1):
            theme = themes[i]
            sample, report = timed_pair(
                executables, env, path_audit(theme), (run + i) % 2, result["parity"]
            )
            if i in previous and previous[i] != report["inputFingerprint"]:
                raise RuntimeError(f"Inputs changed across passes for {theme.name}")
            previous[i] = report["inputFingerprint"]
            sample["index"] = i
            grades[report["grade"] or "none"] += 1
            states[report["state"]] += 1
            samples.append(sample)
            portfolio["pending"] = {
                "samples_ns": samples,
                "grades_rust": grades,
                "states_rust": states,
                "fingerprints": previous,
            }
            save()
            if n % 10 == 0 or n == len(themes):
                print(
                    f"Pass {run + 1}/{passes}, {n}/{len(themes)} themes, "
                    f"Rust {sum(p['rust'] for p in samples) / 1e9:.2f}s, "
                    f"Blood {sum(p['blood'] for p in samples) / 1e9:.2f}s, "
                    f"full matches {sum('different_fields' not in p for p in samples)}",
                    flush=True,
                )
        digest = hashlib.sha256("".join(previous[i] for i in range(len(themes))).encode()).hexdigest()
        if digest != portfolio.setdefault("input_digest", digest):
            raise RuntimeError("Input fingerprints changed since the saved run")
        portfolio.pop("pending", None)
        portfolio["passes"].append(
            {
                "summary": summary(samples),
                "grades_rust": dict(grades),
                "states_rust": dict(states),
                "samples_ns": samples,
            }
        )
        save()
    samples = [p for run in portfolio["passes"] for p in run["samples_ns"]]
    unstable = {p["index"] for p in samples if "different_fields" in p}
    deadlines = {p["index"] for p in samples if "deadline_mentions" in p}
    result["parity"].update(
        pairs=len(samples),
        full_matches=sum("different_fields" not in p for p in samples),
        matching_scores=sum(not p.get("scores_differ") for p in samples),
        themes_with_differences=sorted(unstable),
        themes_with_deadlines=sorted(deadlines),
    )
    if samples:
        portfolio["all"] = summary(samples)
        for label, excluded in [
            ("matched_every_pass", unstable),
            ("without_deadlines", deadlines),
            ("without_video", video),
        ]:
            group = [p for p in samples if p["index"] not in excluded]
            if group:
                portfolio[label] = summary(group)


def capture(*args):
    p = subprocess.run(args, capture_output=True, text=True, check=True)
    return p.stdout.splitlines()[0]


def describe(exe):
    return {
        "bytes": exe.stat().st_size,
        "sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "version": capture(exe, "version"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", type=Path, default=RUST)
    parser.add_argument("--blood", type=Path, default=BLOOD)
    parser.add_argument("--themes", type=Path, required=True, help="Directory of generated theme folders")
    parser.add_argument("--runtime", type=Path, default=REVIEWED)
    parser.add_argument("--example", required=True, help="Theme folder under --themes for focused timings")
    parser.add_argument("--passes", type=int, default=2)
    parser.add_argument("--resume", action="store_true", help="Continue after the last complete pair")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--quick", action="store_true", help="Smoke test only, two pairs per focused workload"
    )
    args = parser.parse_args()
    if args.passes < 0:
        parser.error("passes must be nonnegative")
    exe = {"rust": args.rust.resolve(strict=True), "blood": args.blood.resolve(strict=True)}
    if exe["rust"].samefile(exe["blood"]):
        parser.error("supply two different executables")
    target = args.output or WORK / ("quick.json" if args.quick else "results.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    example = (args.themes / args.example).resolve(strict=True)
    themes = sorted(
        p.parent
        for p in args.themes.resolve().glob("*/colors.toml")
        if p.is_file() and not p.is_symlink() and not p.parent.is_symlink()
    )
    cpu = next(
        line.split(":")[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    versions = {name: describe(exe[name]) for name in ENGINES}
    rules = {info["version"].split(" · ")[1] for info in versions.values()}
    if len(rules) != 1:
        parser.error("rules versions must match")
    result = {
        "start_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "seed": SEED,
        "cpu": cpu,
        "os": platform.system() + " " + platform.release(),
        "python": platform.python_version(),
        "blood_compiler": capture("blood", "--version"),
        "ffmpeg": capture("ffmpeg", "-version"),
        "imagemagick": capture(shutil.which("magick") or "convert", "-version"),
        "source": capture("git", "-C", ROOT, "rev-parse", "HEAD"),
        "analyzers": versions,
        "parity": {"max_tolerated_delta": 0},
        "focused": {},
        "portfolio": {"passes": []},
    }

    if args.resume:
        saved = json.loads(target.read_bytes())
        for key in ("cpu", "os", "seed", "source", "analyzers", "ffmpeg", "imagemagick", "python"):
            if result[key] != saved[key]:
                parser.error(f"Cannot resume. Changed {key}")
        if args.quick or "end_utc" in saved or len(saved["portfolio"]["passes"]) >= args.passes:
            parser.error("Expected incomplete benchmark and at least one remaining pass")
        if saved["example"]["name"] != example.name:
            parser.error("The example changed")
        saved.setdefault("resumed_utc", []).append(result["start_utc"])
        result = saved

    def save():
        tmp = target.with_suffix(".partial")
        tmp.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        tmp.replace(target)

    with TemporaryDirectory(dir=WORK) as tmp:
        base = Path(tmp)
        picture = next(
            p for p in current_inputs(example) if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        )
        env = fixture(
            base,
            example,
            picture,
            args.runtime,
            example.name.removeprefix("omarchy-").removesuffix("-theme"),
        )
        envs = {name: dict(env, XDG_CACHE_HOME=str(base / name[0])) for name in ENGINES}
        if not args.resume:
            focused(base, exe, envs, example, result, args.quick)
            save()
        else:
            for one in envs.values():
                (Path(one["XDG_CACHE_HOME"]) / "theme-report").mkdir(parents=True)
            # Prime each binary once without reading any test theme or retaining a timed result.
            for name in ENGINES:
                execute(exe[name], ["rules"], envs[name])
        if not args.quick and args.passes:
            portfolio(exe, envs, themes, args.passes, result, save)
    if versions != {name: describe(exe[name]) for name in ENGINES}:
        raise RuntimeError("Benchmark executables changed during measurement")
    result["end_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    save()
    print(f"Saved {target}", flush=True)
    print(result["parity"], flush=True)


if __name__ == "__main__":
    main()
