"""Figure 1: data generation pipeline (production design) with source types and arrival timing in the swim lanes.

Meaning is carried by shape, outline and line style, not colour (design doc 8.4). Nodes implemented in the PoC carry a "PoC" tag.
Arrival timings are design assumptions for the production system, not measurements.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse, FancyArrowPatch, Polygon, Rectangle

from .common import Paths

W, H = 16.0, 11.5          # drawing units (cm-ish)


def _box(ax, x, y, w, h, text, shape="rect", dashed=False, double=False, poc=False, fs=5.6):
    ls = (0, (3, 2)) if dashed else "-"
    kw = dict(edgecolor="black", facecolor="white", linewidth=0.9, linestyle=ls, zorder=2)
    if shape == "diamond":
        ax.add_patch(Polygon([(x, y + h / 2), (x + w / 2, y + h), (x + w, y + h / 2), (x + w / 2, y)], closed=True, **kw))
    elif shape == "para":
        s = 0.25
        ax.add_patch(Polygon([(x + s, y + h), (x + w, y + h), (x + w - s, y), (x, y)], closed=True, **kw))
    elif shape == "cyl":
        e = 0.12
        ax.add_patch(Rectangle((x, y + e), w, h - 2 * e, **kw))
        ax.add_patch(Ellipse((x + w / 2, y + e), w, 2 * e, **kw))
        ax.add_patch(Ellipse((x + w / 2, y + h - e), w, 2 * e, **{**kw, "zorder": 3}))
        if double:
            ax.add_patch(Rectangle((x - 0.07, y + e - 0.07), w + 0.14, h - 2 * e + 0.14, fill=False, edgecolor="black", linewidth=0.6, zorder=1))
    elif shape == "doc":
        ax.add_patch(Rectangle((x, y + 0.12), w, h - 0.12, **kw))
        ax.plot([x, x + w], [y + 0.12, y + 0.12], color="black", linewidth=0.9, zorder=3)
        ax.plot([x, x + w / 2, x + w], [y + 0.12, y - 0.02, y + 0.12], color="black", linewidth=0.9, zorder=3)
    else:
        ax.add_patch(Rectangle((x, y), w, h, **kw))
    ax.text(x + w / 2, y + h / 2 + (0.0 if shape == "cyl" else 0.04 if shape == "doc" else 0), text, ha="center", va="center", fontsize=fs, zorder=4)
    if poc:
        ax.text(x + w - 0.05, y + h + 0.05, "PoC", ha="right", va="bottom", fontsize=5.5, fontweight="bold", zorder=4,
                bbox=dict(boxstyle="square,pad=0.12", fc="white", ec="black", lw=0.5))
    return (x, y, w, h)


def _arrow(ax, p, q, style="-", color="black"):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=7, linewidth=0.9, linestyle=style, color=color, zorder=1,
                                 shrinkA=0, shrinkB=0))


def _r(b): return (b[0] + b[2], b[1] + b[3] / 2)
def _l(b): return (b[0], b[1] + b[3] / 2)
def _t(b): return (b[0] + b[2] / 2, b[1] + b[3])
def _b(b): return (b[0] + b[2] / 2, b[1])


def draw(paths: Paths | None = None) -> None:
    paths = paths or Paths()
    plt.rcParams.update({"font.family": "DejaVu Sans"})
    fig, ax = plt.subplots(figsize=(7.0, 7.0 * H / W))
    ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
    FS = 5.6

    # swim lanes: solid outline for features, dashed for labels
    ax.add_patch(Rectangle((0.05, 3.45), W - 0.1, H - 3.5, fill=False, edgecolor="black", linewidth=1.0))
    ax.add_patch(Rectangle((0.05, 0.05), W - 0.1, 3.3, fill=False, edgecolor="black", linewidth=1.0, linestyle=(0, (4, 2))))
    ax.text(0.2, H - 0.12, "Features (available at prediction time)", fontsize=6.8, fontweight="bold", va="top")
    ax.text(0.2, 3.25, "Labels (available later)", fontsize=6.8, fontweight="bold", va="top")

    # sources: shape = source type; note = type of data and arrival timing
    src = [("Provet records\n(patients, consultations)", "cyl", "Structured PMS record;\nentered at consultation, before cutoff"),
           ("Nurse structured\nassessment", "doc", "Structured form;\ncompleted at triage, before cutoff"),
           ("OOH owner\nreports", "doc", "Owner-reported, semi-structured;\nbefore or at handover"),
           ("Webhook events\n-> queue", "para", "Event stream, minutes after entry;\nlate entries can land after cutoff")]
    ys = [9.6, 7.95, 6.3, 4.65]
    boxes = []
    for (t, shp, note), y in zip(src, ys):
        boxes.append(_box(ax, 0.3, y, 2.7, 1.0, t, shape=shp, poc=(shp == "cyl"), fs=FS))
        ax.text(0.3, y - 0.12, note, fontsize=5.0, va="top", ha="left", style="italic", zorder=4)

    ing = _box(ax, 6.6, 6.55, 1.4, 1.1, "Ingest and\ndeduplicate", poc=True, fs=FS)
    mp = _box(ax, 8.35, 6.55, 1.2, 1.1, "Map codes\nand units", poc=True, fs=FS)
    va = _box(ax, 9.9, 6.4, 1.4, 1.4, "Validate", shape="diamond", poc=True, fs=FS)
    qu = _box(ax, 9.9, 4.2, 1.4, 1.15, "Quarantine", shape="cyl", dashed=True, poc=True, fs=FS)
    st = _box(ax, 11.75, 6.55, 1.8, 1.1, "Standardise against\nreference intervals", poc=True, fs=5.3)
    ref = _box(ax, 11.75, 9.2, 1.8, 1.4, "Clinical reference\nrepository\n(versioned)", shape="cyl", double=True, poc=True, fs=5.3)
    cf = _box(ax, 13.95, 6.55, 1.7, 1.1, "Cutoff\nfilter", poc=True, fs=FS)
    jn = _box(ax, 13.95, 4.4, 1.7, 1.0, "Join on assessment\nand revision", poc=True, fs=4.9)
    sn = _box(ax, 12.6, 0.5, 3.1, 1.25, "Versioned training snapshot\n+ manifest + datasheet", shape="cyl", poc=True, fs=5.3)

    va_ = _box(ax, 5.4, 1.5, 2.3, 1.2, "Vet audit and\noutcomes", shape="doc", fs=FS)
    bl = _box(ax, 8.5, 1.5, 2.5, 1.2, "Blinded labelling\nand agreement", fs=FS)
    ax.text(5.4, 1.1, "Clinician review, days to weeks after the visit", fontsize=5.0, style="italic", va="center")

    # source trunk into ingest (solid)
    xt = 6.0
    for b in boxes:
        cy = b[1] + b[3] / 2
        ax.plot([b[0] + b[2], xt], [cy, cy], color="black", linewidth=0.9, zorder=1)
    ax.plot([xt, xt], [boxes[-1][1] + boxes[-1][3] / 2, boxes[0][1] + boxes[0][3] / 2], color="black", linewidth=0.9, zorder=1)
    _arrow(ax, (xt, 7.1), _l(ing))
    _arrow(ax, _r(ing), _l(mp)); _arrow(ax, _r(mp), _l(va)); _arrow(ax, _r(va), _l(st))
    ax.text(11.33, 7.2, "pass", fontsize=4.8, ha="left", va="bottom")
    _arrow(ax, _b(va), _t(qu)); ax.text(10.7, 5.9, "fail", fontsize=4.8, ha="left", va="center")
    _arrow(ax, _r(st), _l(cf)); _arrow(ax, _b(cf), _t(jn))
    _arrow(ax, (15.2, 4.4), (15.2, 1.75))                                  # join -> snapshot
    _arrow(ax, _b(ref), _t(st), style=(0, (1, 2)))                         # configuration (dotted)
    _arrow(ax, _r(va_), _l(bl), style=(0, (4, 2)))                         # labels (dashed)
    ax.plot([11.0, 14.4], [2.1, 2.1], color="black", linewidth=0.9, linestyle=(0, (4, 2)), zorder=1)
    _arrow(ax, (14.4, 2.1), (14.4, 4.4), style=(0, (4, 2)))

    # legend
    ax.plot([0.3, 0.9], [2.6, 2.6], color="black", linewidth=0.9); ax.text(1.0, 2.6, "features", fontsize=5.2, va="center")
    ax.plot([2.2, 2.8], [2.6, 2.6], color="black", linewidth=0.9, linestyle=(0, (4, 2))); ax.text(2.9, 2.6, "labels", fontsize=5.2, va="center")
    ax.plot([0.3, 0.9], [1.9, 1.9], color="black", linewidth=1.2, linestyle=(0, (1, 2))); ax.text(1.0, 1.9, "clinical configuration", fontsize=5.2, va="center")
    ax.text(0.3, 1.2, "PoC = implemented on synthetic data", fontsize=5.2, va="center")

    fig.subplots_adjust(0.005, 0.005, 0.995, 0.995)
    paths.figures.mkdir(parents=True, exist_ok=True)
    fig.savefig(paths.figures / "fig1_pipeline.png", dpi=300)
    fig.savefig(paths.figures / "fig1_pipeline.pdf")
    plt.close(fig)


if __name__ == "__main__":
    draw()
