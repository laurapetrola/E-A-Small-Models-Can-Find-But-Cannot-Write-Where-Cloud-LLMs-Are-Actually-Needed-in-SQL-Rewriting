#!/usr/bin/env python3
"""F1 - the five arms, drawn as a grid rather than a pipeline.

One row per arm, two columns (FIND, WRITE); fill color marks local vs. cloud. Matches the
grayscale, hand-drawn-free style of F3/F4/F5, and uses the same arm and role names as the
paper and Table 2, so the vocabulary is taught by the figure instead of assumed.

Deliberately NOT drawn with arrows between the arms: they are five independent configurations
over the same queries, not pipeline stages that feed into one another. The first version drew
arrows (raw -> aided-local -> aided-cloud -> ceiling -> monolithic) and readers took them as a
pipeline; this grid replaces it.

Width is fixed by \\columnwidth (~3.3 in); two box columns is what fits without shrinking the font.
"""
import matplotlib
matplotlib.use("Agg")
# TrueType (Type 42) fonts: some camera-ready checks reject Type 3
matplotlib.rcParams["pdf.fonttype"] = 42
matplotlib.rcParams["ps.fonttype"] = 42
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

OUT = "documentation/article/experimentation_article/figures"

LOCAL, CLOUD = "white", "0.72"
X_FIND, X_WRITE, BW = 1.70, 2.60, 0.84
X_SPAN = (X_FIND + X_WRITE) / 2
BW_SPAN = (X_WRITE + BW / 2) - (X_FIND - BW / 2)
BH, X_LAB = 0.36, 1.22

ROWS = [
    ("Raw",         2.00, None,                 ("one local model does both",  LOCAL)),
    ("Aided-Local", 1.58, (("local", LOCAL), ("local", LOCAL)),  None),
    ("Aided-Cloud", 1.16, (("local", LOCAL), ("cloud", CLOUD)),  None),
    ("Ceiling",     0.74, (("cloud", CLOUD), ("cloud", CLOUD)),  None),
    ("Monolithic",  0.32, None,                 ("one cloud model does both",  CLOUD)),
]

fig, ax = plt.subplots(figsize=(3.32, 2.62))
ax.set_xlim(-0.04, 3.10); ax.set_ylim(-0.20, 2.52); ax.axis("off")


def box(x, y, w, t, fc, fs=7.0):
    ax.add_patch(FancyBboxPatch((x - w / 2, y - BH / 2), w, BH,
                 boxstyle="round,pad=0.010,rounding_size=0.04",
                 facecolor=fc, edgecolor="black", lw=1.0, zorder=2))
    ax.text(x, y, t, ha="center", va="center", fontsize=fs, zorder=3)


for x, t in ((X_FIND, "FIND"), (X_WRITE, "WRITE")):
    ax.text(x, 2.38, t, ha="center", va="center", fontsize=7.2, weight="bold")
ax.text(X_LAB, 2.38, "arm", ha="right", va="center", fontsize=7.2,
        weight="bold", style="italic", color="0.35")

for label, y, pair, span in ROWS:
    ax.text(X_LAB, y, label, ha="right", va="center", fontsize=7.5, weight="bold")
    if span:
        box(X_SPAN, y, BW_SPAN, span[0], span[1], fs=6.6)
    else:
        box(X_FIND,  y, BW, pair[0][0], pair[0][1])
        box(X_WRITE, y, BW, pair[1][0], pair[1][1])

for x, fc, t in ((0.22, LOCAL, "local ($\\leq$8B, zero marginal API cost)"),
                 (2.12, CLOUD, "cloud (paid API)")):
    ax.add_patch(FancyBboxPatch((x, -0.13), 0.13, 0.13,
                 boxstyle="round,pad=0.004,rounding_size=0.02",
                 facecolor=fc, edgecolor="black", lw=0.8))
    ax.text(x + 0.18, -0.065, t, ha="left", va="center", fontsize=6.0, color="0.2")

fig.tight_layout(pad=0.10)
_kw = dict(bbox_inches="tight", pad_inches=0.02)
fig.savefig(f"{OUT}/F1_concept.pdf", **_kw)
fig.savefig(f"{OUT}/F1_concept.png", dpi=220, **_kw)
print("  OK 3.32 x 2.62 in - grid, no arrows")
