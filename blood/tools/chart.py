"""Render a self-contained, responsive time comparison from a completed run."""

import argparse
import json
import math
from pathlib import Path

from benchmark import WORK

TEMPLATE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Theme Report · Before and after</title>
<style>
* { box-sizing: border-box }
body { margin: 0; font: 14px/1.4 var(--font-sans, system-ui); color: var(--foreground, CanvasText) }
table { width: 100%; border-collapse: collapse; table-layout: fixed; font-variant-numeric: tabular-nums }
th,td { text-align: right; padding: 12px 0; vertical-align: middle }
th { font-weight: 550 }
tr { border-bottom: 1px solid var(--border, color-mix(in srgb, currentColor 16%, transparent)) }
tr>*:first-child { text-align: left; width: 33%; padding-right: 4px }
tr>*:last-child { width: 35%; padding-left: 5% }
thead { font-size: 12px; color: var(--muted-foreground, GrayText) }
thead th { padding: 4px 0 9px }
thead th:last-child { text-align: left }
tbody td { white-space: nowrap }
td span { display: flex; align-items: center; gap: 9px }
i { display: block; flex: 1; height: 8px; background: var(--secondary, color-mix(in srgb, currentColor 9%, transparent)); border-radius: 2px }
b { display: block; height: 8px; background: var(--chart-2, teal); border-radius: 2px }
em { font-style: normal; min-width: 6ch; font-weight: 550 }
small { display: block; font-size: 12px; color: var(--muted-foreground, GrayText); margin-top: 10px }
@media (max-width:510px) {
    body { font-size: 12px }
    tr>*:first-child { width: 34% }
    tr>*:last-child { width: 25%; padding-left: 3% }
    thead { font-size: 11px }
    thead th:last-child { text-align:right }
    td span { display: block }
    i,b { height: 5px }
    i { margin-bottom: 3px }
    em { font-size: 12px }
    small { font-size: 11px }
}
</style>
<table aria-label="Theme Report release executables, elapsed time by task">
<thead><tr><th scope="col">Task</th><th scope="col">Rust</th><th scope="col">Blood</th>
<th scope="col">Time saved</th></tr></thead>
<tbody>ROWS</tbody>
</table>
<small>Theme Report · Collection times average PASSES full passes. Other rows show median time.
Bars show time saved relative to Rust on a common 0–MAX% scale.</small>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", default=WORK / "results.json")
    args = parser.parse_args()
    data = json.loads(args.results.read_bytes())
    portfolio = data["portfolio"]
    passes = len(portfolio["passes"])
    if not passes or "end_utc" not in data:
        parser.error("need a completed collection benchmark")
    rows = []
    for key, label in [("all", "All {} themes"), ("without_video", "{} without video")]:
        if key not in portfolio:
            continue
        group = portfolio[key]
        if key == "without_video" and group["pairs"] == portfolio["all"]["pairs"]:
            continue
        values = [group[name]["sum_seconds"] / passes for name in ("rust", "blood")]
        rows.append((label.format(group["pairs"] // passes), *values, "s"))
    if len(rows) == 2:
        videos = len(portfolio["video_themes"])
        rows.append((f"{videos} with video", rows[0][1] - rows[1][1], rows[0][2] - rows[1][2], "s"))
    for key, label in [
        ("release_audit", "Release audit"),
        ("force_current", "Forced refresh"),
        ("cached", "Cached audit"),
        ("state", "Read saved state"),
    ]:
        group = data["focused"][key]["summary"]
        values = [group[name]["median_ms"] for name in ("rust", "blood")]
        rows.append((label, *values, "ms"))
    scale = max(5, math.ceil(max(abs(100 * (1 - b / a)) for _, a, b, _ in rows) / 5) * 5)
    output = []
    for label, before, after, unit in rows:
        pct = (1 - after / before) * 100
        spec = ".1f" if unit == "s" else ",.0f" if before >= 100 else ".2f"
        output.append(
            f'<tr><th scope="row">{label}</th><td>{before:{spec}} {unit}</td>'
            f"<td>{after:{spec}} {unit}</td><td><span>"
            f'<i aria-hidden="true"><b style="width:{100 * abs(pct) / scale:.3f}%"></b></i>'
            f"<em>{pct:.1f}%</em></span></td></tr>"
        )
    html = (
        TEMPLATE.replace("ROWS", "\n".join(output))
        .replace("PASSES", str(passes))
        .replace("MAX", str(scale))
    )
    args.results.with_name("comparison.html").write_text(html)


if __name__ == "__main__":
    main()
