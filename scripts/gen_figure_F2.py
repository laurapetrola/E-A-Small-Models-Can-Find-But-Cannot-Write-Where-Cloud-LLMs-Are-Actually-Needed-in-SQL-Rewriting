"""F2 - the path of one run through the harness (does not read a store).

Flows left to right in a `figure*` spanning \\textwidth (~7 in), with the four outcomes stacked
on the right. The figure must show: FIND and WRITE as separate steps (the paper's thesis); the
S=1 gate as execution-based, not an LLM judge; an incomplete attempt drawn visually outside the
main flow, as a dashed span covering FIND..GATE (we cannot tell where those runs died, so the
arrow must not hang from a single node); and the dotted re-strategy loop back to FIND.

The original time is measured only inside the executor, after WRITE. Do not draw a baseline node
before FIND: it implies the model sees the original's runtime when choosing a strategy, which it
does not (the architect reads EXPLAIN without ANALYZE).

Boxes are rounded, never diamonds - branching is read from the labeled edges, not the shape.
"""
import matplotlib
matplotlib.use("Agg")
# TrueType (Type 42) fonts: some camera-ready checks reject Type 3
matplotlib.rcParams["pdf.fonttype"] = 42
matplotlib.rcParams["ps.fonttype"] = 42
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

OUT = "documentation/article/experimentation_article/figures"
Y = 1.42

NOS = {
 "Q":  (0.50, Y,   0.82, 0.50, "ORIGINAL",        "query",                            "white", False),
 "F":  (1.78, Y,   1.00, 0.50, "FIND",            "derive the strategy",              "white", False),
 "W":  (3.08, Y,   1.12, 0.50, "WRITE",           "dialect SQL emission",             "white", False),
 "S1": (4.60, Y,   1.58, 0.82, "S=1 GATE",        "time original + rewrite\nwarm-up + median of 3\nrow count + MD5 result hash", "0.80", False),
 "TB": (3.19, 2.78,1.86, 0.62, "INCOMPLETE ATTEMPT","no strategy, no rewrite\nnever in a denominator","0.93", True),
 "MF": (6.52, 2.52,1.52, 0.50, "Mechanical Failure (mech_f)", "does not execute / timeout", "0.93", False),
 "EQ": (6.52, 1.86,1.52, 0.50, "Semantic Divergence (sem_d)", "hash mismatch",             "0.93", False),
 "NG": (6.52, 1.00,1.52, 0.50, "No Gain (neu / reg)",         "S=1, no runtime gain",      "0.93", False),
 "LD": (6.52, 0.34,1.52, 0.50, "Speedup (spd)",               "S=1, faster beyond threshold", "white", False),
}
ARROWS = [("Q","F",""), ("F","W",""), ("W","S1",""),
         ("S1","MF",""), ("S1","EQ",""), ("S1","NG",""), ("S1","LD","")]

fig, ax = plt.subplots(figsize=(7.20, 3.02))
ax.set_xlim(-0.05, 7.40); ax.set_ylim(-0.08, 3.26); ax.axis("off")

def edge(k):
    x, y, w, h, *_ = NOS[k]; return x, y, w, h

for k, (x, y, w, h, t, sub, fc, dash) in NOS.items():
    ax.add_patch(FancyBboxPatch((x-w/2, y-h/2), w, h,
                 boxstyle="round,pad=0.012,rounding_size=0.05", facecolor=fc,
                 edgecolor="black", lw=1.0, linestyle=(0,(2.5,1.6)) if dash else "solid", zorder=2))
    dy = 0.06 if sub.count("\n") == 2 else 0.0      # three subtitle lines: raise the title
    ax.text(x, y+0.10+3*dy, t, ha="center", va="center", fontsize=7.0 if len(t) <= 20 else 5.9,
            weight="bold", zorder=3)
    ax.text(x, y-0.13+dy/2, sub, ha="center", va="center", fontsize=6.0, color="0.25",
            linespacing=1.25, zorder=3)

def arrow(p0, p1, lbl="", rad=0.0, dotted=False, lab=None, fs=5.4):
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=8, lw=0.95,
                 color="0.35" if dotted else "black", shrinkA=1, shrinkB=2,
                 linestyle=(0,(1.6,1.6)) if dotted else "solid",
                 connectionstyle=f"arc3,rad={rad}", zorder=1 if dotted else 4))
    if lbl:
        lx, ly = lab if lab else ((p0[0]+p1[0])/2, (p0[1]+p1[1])/2 + 0.12)
        ax.text(lx, ly, lbl, ha="center", va="center", fontsize=fs, zorder=5,
                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none"))

for a, b, lbl in ARROWS:
    xa, ya, wa, _ = edge(a); xb, yb, wb, _ = edge(b)
    if abs(ya - yb) < 0.01:
        arrow((xa+wa/2, ya), (xb-wb/2, yb), lbl)
    else:
        arrow((xa+wa/2, ya + (0.16 if yb > ya else -0.16)), (xb-wb/2-0.035, yb), rad=0.0)

_x0, _x1, _yv = 1.78, 4.60, 1.96
ax.plot([_x0, _x1], [_yv, _yv], ls=(0,(2.5,1.6)), lw=0.95, color="0.35", zorder=1)
for _x in (_x0, _x1):
    ax.plot([_x, _x], [_yv, Y+0.26], ls=(0,(2.5,1.6)), lw=0.95, color="0.35", zorder=1)
arrow(((_x0+_x1)/2, _yv), ((_x0+_x1)/2, 2.78-0.31),
     "no output within budget\n(2,400 s socket · 450 s FIND)", lab=((_x0+_x1)/2, 2.22), fs=6.0)
arrow((4.60, Y-0.41), (1.78, Y-0.25), "re-strategy (decomposed arms)", rad=-0.55, dotted=True,
     lab=(3.19, 0.13), fs=6.0)

fig.tight_layout(pad=0.12)
_kw = dict(bbox_inches="tight", pad_inches=0.02)
fig.savefig(f"{OUT}/F2_harness.pdf", **_kw); fig.savefig(f"{OUT}/F2_harness.png", dpi=220, **_kw)
print("  OK 7.20 x 3.02 in")
