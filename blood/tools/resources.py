"""Supplementary Linux CPU and peak-memory samples for a real forced audit.

An optional installed build is compared separately from the matched pair. Every
order runs equally often. These launches use a memory file for output, so their
elapsed times stay separate from the main pipe-based benchmark.
"""

import argparse
import json
import os
import time
from itertools import permutations
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from benchmark import WORK, current_inputs, describe
from paired import BLOOD, CURRENT, REVIEWED, RUST, compare, fixture


def measure(exe, env):
    # wait4 reports child CPU time and the largest individual RSS peak, not
    # the sum across simultaneously resident processes.
    args = [str(exe), *CURRENT, "--force"]
    with os.fdopen(os.memfd_create("audit-output"), "w+b") as out:
        actions = [(os.POSIX_SPAWN_DUP2, out.fileno(), 1)]
        start = time.perf_counter_ns()
        pid = os.posix_spawn(str(exe), args, env, file_actions=actions)
        _, status, usage = os.wait4(pid, 0)
        elapsed = time.perf_counter_ns() - start
        if os.waitstatus_to_exitcode(status):
            raise RuntimeError(f"Failed to audit using {exe}")
        out.seek(0)
        report = json.load(out)
    return report, {
        "wall_ms": elapsed / 1e6,
        "cpu_ms": 1000 * (usage.ru_utime + usage.ru_stime),
        "peak_kib": usage.ru_maxrss,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", type=Path, default=RUST)
    parser.add_argument("--installed", type=Path)
    parser.add_argument("--runtime", type=Path, default=REVIEWED)
    parser.add_argument("--theme", type=Path, required=True)
    parser.add_argument("--blood", type=Path, default=BLOOD)
    parser.add_argument("--output", type=Path, default=WORK / "resources.json")
    args = parser.parse_args()
    programs = {"rust": args.rust.resolve(strict=True), "blood": args.blood.resolve(strict=True)}
    if args.installed:
        programs["installed"] = args.installed.resolve(strict=True)
    data = {
        "analyzers": {k: describe(v) for k, v in programs.items()},
        "theme": args.theme.name,
        "orders": [],
        "samples": {k: [] for k in programs},
        "medians": {},
    }
    WORK.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=WORK) as tmp:
        base = Path(tmp)
        image = next(p for p in current_inputs(args.theme) if p.suffix.lower() in {".jpg", ".png", ".webp"})
        env = fixture(
            base,
            args.theme,
            image,
            args.runtime,
            args.theme.name.removeprefix("omarchy-").removesuffix("-theme"),
        )
        envs = {k: dict(env, XDG_CACHE_HOME=str(base / k[0])) for k in programs}
        reference = None
        for order in [tuple(programs), *list(permutations(programs)) * (2 if args.installed else 6)]:
            for k in order:
                report, resources = measure(programs[k], envs[k])
                if reference is None:
                    reference = report
                    assert reference["runtimeContract"]["status"] == "reviewed" and reference["grade"]
                compare(reference, report)
                if data["orders"]:
                    data["samples"][k].append(resources)
            data["orders"].append(order)
        data["orders"].pop(0)
    for k, samples in data["samples"].items():
        data["medians"][k] = {key: median(row[key] for row in samples) for key in samples[0]}
        print(k, data["medians"][k])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
