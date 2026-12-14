"""Redraw the README charts from saved observations. Only this script needs matplotlib."""

import csv
from decimal import Decimal
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
INK, WHITE, MUTED = "#0d152b", "#f5f8ff", "#b8c7e2"
BLUE, MINT, PURPLE = "#86baff", "#69f5d1", "#b3a2ff"


def read(name):
    with (ROOT / "benchmarks" / "data" / name).open(newline="") as stream:
        return list(csv.DictReader(stream))


def value(rows, column):
    return median(Decimal(r[column]) for r in rows)


def label(ax, x, y, text, size=21, color=WHITE, bold=False, align="left", mono=False):
    ax.text(x, y, text, va="center", ha=align, color=color, size=size,
            weight="bold" if bold else "normal",
            family="DejaVu Sans Mono" if mono else "DejaVu Sans")


def panel(height, tag, title):
    fig = plt.figure(figsize=(1080 / 72, height / 72), facecolor=INK)
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, 1080), ylim=(height, 0))
    ax.axis("off")
    label(ax, 42, 43, tag, 19, MINT, True, mono=True)
    label(ax, 1038, 43, "M4 MAC MINI", 19, MUTED, True, "right", mono=True)
    label(ax, 40, 97, title, 36, WHITE, True)
    return ax


def bar(ax, x, y, width, height, color):
    ax.add_patch(FancyBboxPatch((x, y - height / 2), width, height,
                               boxstyle="round,pad=0,rounding_size=5",
                               facecolor=color, linewidth=0))


def save(ax, name):
    ax.figure.savefig(ROOT / "docs" / name, dpi=144, metadata={"Software": None})
    plt.close(ax.figure)


def warm_builds():
    trials = [r for r in read("ios-builds.csv") if r["condition"] == "warm"]
    ax = panel(420, "WISPLY  /  WARM iOS BUILD", "Time until all four requests finished")
    x, scale = 249, 25
    for tick in range(0, 31, 5):
        xx = x + tick * scale
        ax.plot([xx, xx], [146, 302], color="#354059", lw=1.2, zorder=0)
        label(ax, xx, 327, str(tick) + " s", 18, MUTED, align="center")
    for mode, name, y, color in [("queue", "Queued", 181, BLUE),
                                  ("share", "Shared", 267, MINT)]:
        rows = [r for r in trials if r["mode"] == mode]
        launches = {int(r["xcode_launches"]) for r in rows}
        if len(rows) != 4 or len(launches) != 1 or any(
                r["swift_files"] != "0" or r["requests"] != r["successful"]
                or r["requests"] != "4" for r in rows):
            raise ValueError("Expected four successful warm trials per mode")
        count = launches.pop()
        elapsed = value(rows, "seconds")
        label(ax, 42, y - 12, name, 27, WHITE, True)
        label(ax, 42, y + 17, f"{count} Xcode launch" + ("es" if count != 1 else ""), 18, MUTED)
        width = float(elapsed) * scale
        bar(ax, x, y, width, 44, color)
        label(ax, x + width + 17, y, f"{elapsed:.2f} s", 26, color, True)
        ax.texts[-1].set_bbox({"facecolor": INK, "edgecolor": "none", "pad": 3})
    label(ax, 42, 383, "Median of 4 trials per mode  ·  Same inputs  ·  No Swift files recompiled", 21, MUTED)
    save(ax, "warm-builds.png")


def swift_pairs():
    trials = read("swift.csv")
    ax = panel(420, "SWIFT  /  TWO SEPARATE OUTPUTS", "Taking turns used less memory and took longer")
    for x, text in [(283, "Peak footprint"), (691, "Time for both")]:
        label(ax, x, 156, text, 22, MUTED, True)
    for mode, name, y, color in [("parallel", "Parallel", 208, BLUE),
                                 ("macslim", "MacSlim slot", 263, MINT),
                                 ("serial", "Plain sequence", 318, PURPLE)]:
        rows = [r for r in trials if r["mode"] == mode]
        if len(rows) != 6:
            raise ValueError("Expected six Swift pairs per mode")
        mib, secs = value(rows, "peak_MiB"), value(rows, "seconds")
        label(ax, 42, y, name, 22, WHITE, True)
        bar(ax, 283, y, float(mib), 27, color)
        label(ax, 521, y, f"{mib:.1f} MiB", 21, color, True)
        bar(ax, 691, y, float(secs) * 90, 27, color)
        label(ax, 927, y, f"{secs:.3f} s", 21, color, True)
    label(ax, 42, 383, "Medians of 6 pairs per mode  ·  Memory sampled across both process trees", 20, MUTED)
    save(ax, "swift-pairs.png")


if __name__ == "__main__":
    warm_builds()
    swift_pairs()
