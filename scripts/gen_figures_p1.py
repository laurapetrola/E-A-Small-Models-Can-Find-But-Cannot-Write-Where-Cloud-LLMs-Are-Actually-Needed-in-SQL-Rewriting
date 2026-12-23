"""Generates figures F3, F4 and F5 for P1, directly from the stores.

No number is typed by hand - everything comes from `.cache/suggestions_*`. Cells with different n
are truncated to the same n before comparing, and reach is never compared across different n (F3, F4).
F5 is a run-level distribution: it uses all completed runs (mixed n in {3, 5}), untruncated.
Grayscale throughout: markers and hatching carry the distinction, not color alone, since EDBT prints
in black and white. Titles are omitted on purpose (the caption carries the description, and the
embedded title was clipped in the PDF).

Outcome labels follow the paper's section 4.1 taxonomy. `no_gain` is one store outcome but two
paper categories (regression and neutral); the split is data-backed.
"""
import argparse, glob, json, collections, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 2026-12-22, FRAME F1: excluded lands come ONLY from the manifest, through f1_frame
# (`P1_FRAME=base` = the 487 pre-revalidation lands).
import f1_frame as F  # noqa: E402
import matplotlib
matplotlib.use("Agg")
# TrueType (Type 42) fonts: some camera-ready checks reject Type 3
matplotlib.rcParams["pdf.fonttype"] = 42
matplotlib.rcParams["ps.fonttype"] = 42
import matplotlib.pyplot as plt

OUT = "documentation/article/experimentation_article/figures"

# Drawn at print size: these figures are included at \\columnwidth (~232 pt = 3.2 in). Enlarging
# figsize makes LaTeX shrink them, and the text with them.
WIDTH = 3.30
matplotlib.rcParams.update({"font.size": 7, "axes.labelsize": 7, "xtick.labelsize": 7,
                            "ytick.labelsize": 7, "legend.fontsize": 6.5, "axes.linewidth": 0.6,
                            "hatch.linewidth": 0.5, "xtick.major.width": 0.6,
                            "ytick.major.width": 0.6})


def reach(store, cap=3, model_filter=None, only=None):
    """Queries with >=1 land, truncating each query to its first `cap` REAL runs.

    `only`: set of query_hash — restricts the denominator to these queries (matched denominators).
    """
    d = collections.defaultdict(list)
    for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        if model_filter and model_filter not in str(r.get("model")):
            continue
        w = r.get("writer")
        w = w.get("model") if isinstance(w, dict) else w
        if r.get("outcome") == "timeout" and not w:
            continue
        d[r.get("query_hash")].append(F.outcome(r, f))   # excluded land => "excluded" (still a run)
    d = {q: v[:cap] for q, v in d.items() if only is None or q in only}
    return sum(1 for v in d.values() if "rewrite_correct" in v), len(d)


def queries(store, model_filter=None):
    """Set of query_hash with >=1 real run in the store (same filter as `reach`)."""
    qs = set()
    for f in glob.glob(f".cache/suggestions_{store}/*.json"):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        if model_filter and model_filter not in str(r.get("model")):
            continue
        w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
        if r.get("outcome") == "timeout" and not w:
            continue
        qs.add(r.get("query_hash"))
    return qs


def f3():
    """THE WRITER LAW: gain × strength of the finder alone, per writer class."""
    models = [
        ("mistral", "p1_mistral_raw", "p1_mistral_aided_local", "p1cloud_mistral_flash"),
        ("llama", "p1_llama_raw", "p1_llama_aided_local", "p1cloud_llama_flash"),
        ("qwen3:8b", "p1_qwen_aided_local_raw", "p1_qwen_aided_local", "p1cloud_qwen_flash"),
        ("deepseek-r1", "p1_deepseek_raw", "p1_deepseek_aided_local", "p1cloud_deepseek_flash"),
    ]
    xs, local_gain, cloud_gain, labels = [], [], [], []
    for model, s_raw, s_local, s_cloud in models:
        a, _ = reach(s_raw); b, _ = reach(s_local); c, _ = reach(s_cloud)
        xs.append(a); local_gain.append(b - a); cloud_gain.append(c - a); labels.append(model)

    fig, ax = plt.subplots(figsize=(WIDTH, 1.98))
    ax.axhline(0, color="black", lw=0.8, zorder=1)
    ax.scatter(xs, cloud_gain, s=32, marker="o", facecolors="white", edgecolors="black",
               lw=1.1, zorder=3, label="Cloud writer (deepseek-v4-flash)")
    ax.scatter(xs, local_gain, s=28, marker="s", facecolors="black", edgecolors="black",
               zorder=3, label="Local writer (qwen2.5-coder:7b)")
    for x, y1, y2, r in zip(xs, cloud_gain, local_gain, labels):
        # qwen (x=6) and deepseek-r1 (x=7) are neighbors: one is labeled to the left of its marker,
        # the other below it; otherwise each name lands on the other model's point.
        # 2026-12-22 (frame F1): the label goes left only when the right-hand neighbour is ADJACENT
        #    (<= 1 query). With xs = [1, 3, 5, 7] the old rule ("2nd largest x") put "qwen3:8b" on
        #    top of "llama", which ended up at the same height (+7).
        if x == max(xs):
            pos = [((4, -10), "center"), ((4, -10), "center")]
        elif x == sorted(xs)[-2] and max(xs) - x <= 1:
            pos = [((-5, -2.5), "right"), ((-5, -2.5), "right")]
        else:
            pos = [((6, -2.5), "left"), ((0, -10), "center")]
        for y, (xy, ha) in zip((y1, y2), pos):
            ax.annotate(r, (x, y), textcoords="offset points", xytext=xy, fontsize=7, ha=ha)
    ax.set_xlabel("Raw discovery coverage (of 21 queries)")
    ax.set_xlim(0.2, 8.2)
    ax.set_ylabel("Net coverage change\nvs. Raw (queries)")
    ax.set_ylim(min(local_gain) - 3.6, max(cloud_gain) + 2.2)
    ax.legend(loc="upper right", framealpha=1, handletextpad=0.3, borderpad=0.35)
    ax.grid(axis="y", ls=":", lw=0.5, alpha=0.6)
    ax.set_axisbelow(True)
    ax.set_xticks(sorted(set(xs)))
    fig.tight_layout(pad=0.2)
    fig.savefig(f"{OUT}/F3_writer_law.pdf")
    fig.savefig(f"{OUT}/F3_writer_law.png", dpi=200)
    print(f"  F3: x(raw)={xs} · cloud={cloud_gain} · local={local_gain}")


def f4():
    """THE FOUR QUADRANTS: raw × aided-cloud, per benchmark and engine."""
    quad = [
        ("TPC-DS\nPostgreSQL", ("p1_qwen_aided_local_raw", None), ("p1cloud_qwen_flash", None)),
        ("TPC-DS\nMySQL", ("tpcds_mysql", "noplan"), ("p1cloud_qwen_flash_mysql", None)),
        ("IMDb\nPostgreSQL", ("p1_qwen_aided_local_imdb_raw", None), ("p1cloud_qwen_flash_imdb", None)),
        ("IMDb\nMySQL", ("p1_qwen_aided_local_imdb_mysql_raw", None), ("p1cloud_qwen_flash_imdb_mysql", None)),
    ]
    labels, praw, pcloud, den = [], [], [], []
    for model, (sr, fr), (sc, fc) in quad:
        # MATCHED DENOMINATORS (2026-12-13): Raw is counted only on the queries the cloud cell also
        # has. On TPC-DS/MySQL C4 has 17 queries (q40, q50, q73, q81 cut for budget on 08-31);
        # previously Raw was over 21 (5/21 = 24%) and cloud over 17.
        b, qb = reach(sc, 3, fc); a, qa = reach(sr, 3, fr, only=queries(sc, fc))
        labels.append(model); praw.append(100 * a / qa); pcloud.append(100 * b / qb)
        den.append(f"{a}/{qa} → {b}/{qb}")

    x = range(len(labels)); w = 0.38
    fig, ax = plt.subplots(figsize=(WIDTH, 1.95))
    ax.bar([i - w/2 for i in x], praw, w, label="Raw",
           color="white", edgecolor="black", hatch="////", lw=0.8)
    ax.bar([i + w/2 for i in x], pcloud, w, label="Aided-Cloud",
           color="0.35", edgecolor="black", lw=0.8)
    white_bg = dict(fc="white", ec="none", pad=0.4)      # keeps gridlines from crossing the number
    for i, (r, n, d) in enumerate(zip(praw, pcloud, den)):
        ax.text(i - w/2, r + 3, f"{r:.0f}%", ha="center", fontsize=7, bbox=white_bg)
        ax.text(i + w/2, n + 3, f"{n:.0f}%", ha="center", fontsize=7, weight="bold", bbox=white_bg)
        ax.text(i, -11, d, ha="center", fontsize=6.5, color="black")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_ylabel("Discovery coverage (%)")
    ax.set_ylim(-15, 112); ax.set_yticks(range(0, 101, 20))
    ax.legend(loc="upper left", framealpha=1, borderpad=0.35)
    ax.grid(axis="y", ls=":", lw=0.5, alpha=0.6)
    ax.set_axisbelow(True)
    fig.tight_layout(pad=0.2)
    fig.savefig(f"{OUT}/F4_quadrants.pdf")
    fig.savefig(f"{OUT}/F4_quadrants.png", dpi=200)
    print(f"  F4: raw={[f'{v:.0f}' for v in praw]} · cloud={[f'{v:.0f}' for v in pcloud]} · den={den}")


def f5():
    """The mechanism behind C1: mechanical-failure collapse when the writer moves from local to cloud.

    This is the headline figure: F3 shows the RESULT (reach gain), F5 shows WHY. Not optional.
    """
    groups = [
        ("Aided-Local", [
            ("qwen/L4", "p1_qwen_aided_local"), ("qwen/SL1", "p1_qwen_aided_local_schemalink"),
            ("deepseek-r1/L5", "p1_deepseek_aided_local"), ("llama/AL-L", "p1_llama_aided_local"),
            ("mistral/AL-M", "p1_mistral_aided_local"), ("qwen/W1", "p1_qwen_aided_local_schemalink_dscoder")]),
        ("Aided-Cloud", [
            ("qwen/C1", "p1cloud_qwen_flash"), ("mistral/P1-1b", "p1cloud_mistral_flash"),
            ("llama/P1-1a", "p1cloud_llama_flash"), ("deepseek-r1/P1-1c", "p1cloud_deepseek_flash")]),
    ]
    ORDER = [("mechanics_failed", "Mechanical Failure (mech_f)", "0.15", ""),
             ("equivalence_failed_semantic", "Semantic Divergence (sem_d)", "0.45", "xxx"),
             ("no_gain", "No Gain (neu / reg)", "0.75", "..."),
             ("rewrite_correct", "Speedup (spd)", "white", "///"),
             ("excluded", "Excl. (non-equiv./vacuous)", "0.6", "++"),
             ("__other__", "Other (timeout, unverified, structural)", "0.9", "\\\\")]
    # 2026-12-22, FRAME F1: the lands excluded by the manifest (q25 vacuous / non-equivalent on SF1)
    #    get their OWN category — never add them to mech_f or no_gain. The run stays in the cell's
    #    denominator (the 2,014-run total does not change).
    n_excl = collections.Counter()
    labels, data = [], []
    for group_name, cells in groups:
        for cell_name, store in cells:
            c = collections.Counter(); n = 0
            for f in glob.glob(f".cache/suggestions_{store}/*.json"):
                try: r = json.load(open(f))
                except Exception: continue
                w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
                o = F.outcome(r, f)
                if o == "timeout" and not w: continue
                c[o] += 1; n += 1
            n_excl[cell_name] = c["excluded"]
            main = [100 * c[k] / n for k, _, _, _ in ORDER[:-1]]
            main.append(100 - sum(main))
            labels.append(cell_name); data.append(main)
        labels.append(""); data.append([0] * len(ORDER))
    labels.pop(); data.pop()

    fig, ax = plt.subplots(figsize=(WIDTH, 2.35))
    base = [0] * len(labels)
    for i, (k, leg, shade, hatch_pat) in enumerate(ORDER):
        vals = [d[i] for d in data]
        ax.bar(range(len(labels)), vals, 0.78, bottom=base, label=leg,
               color=shade, edgecolor="black", lw=0.6, hatch=hatch_pat)
        base = [b + v for b, v in zip(base, vals)]
    for i, d in enumerate(data):
        if sum(d) == 0: continue      # spacer column
        if d[0] < 15:      # bar too short to hold the number: goes above it and sem_d
            ax.text(i, d[0] + d[1] + 2.5, f"{d[0]:.0f}", ha="center", va="bottom", fontsize=6.5,
                    weight="bold", bbox=dict(fc="white", ec="none", pad=0.6))
        else:
            ax.text(i, d[0] / 2, f"{d[0]:.0f}", ha="center", va="center",
                    fontsize=6.5, color="white", weight="bold")
    real_bars = [i for i, r in enumerate(labels) if r]          # no tick at the spacer column
    ax.set_xticks(real_bars)
    ax.set_xticklabels([labels[i] for i in real_bars], fontsize=6.5, rotation=35, ha="right",
                       rotation_mode="anchor")
    ax.tick_params(axis="x", length=0, pad=2)
    ax.set_xlim(-0.55, len(labels) - 0.45)
    ax.set_ylabel("Run outcomes (%)", labelpad=1)
    # arm name under each group, with a line marking its extent
    start, _names = 0, []
    for group_name, cells in groups:
        end = start + len(cells) - 1
        tr = ax.get_xaxis_transform()
        ax.plot([start - 0.4, end + 0.4], [-0.56, -0.56], color="black", lw=0.6,
                transform=tr, clip_on=False)
        _names.append(ax.text((start + end) / 2, -0.58, group_name, ha="center", va="top", fontsize=7,
                              weight="bold", transform=tr))
        start = end + 2
    ax.set_ylim(0, 100)
    h, l = ax.get_legend_handles_labels()
    o = [0, 1, 5, 2, 3, 4]               # longest label ("Other") in column 1, so the legend fits
    _leg = ax.legend([h[i] for i in o], [l[i] for i in o], fontsize=6.5, ncol=2, columnspacing=0.8, handlelength=1.5,
                     handletextpad=0.4, borderpad=0.3, labelspacing=0.3, loc="lower center", framealpha=1,
                     bbox_to_anchor=(0.46, 1.06), borderaxespad=0)
    ax.annotate("", xy=(6.60, 42), xytext=(5.40, 42), arrowprops=dict(arrowstyle="->", lw=1.0, shrinkA=0, shrinkB=0))
    ax.text(6.0, 47, "writer swap", ha="center", va="bottom", fontsize=6.5, style="italic", rotation=90)
    fig.subplots_adjust(left=0.125, right=0.995, top=0.79, bottom=0.335)
    _kw = dict(bbox_inches="tight", pad_inches=0.02, bbox_extra_artists=(_leg, *_names))
    fig.savefig(f"{OUT}/F5_mech_f_collapse.pdf", **_kw)
    fig.savefig(f"{OUT}/F5_mech_f_collapse.png", dpi=200, **_kw)
    mf = [d[0] for d in data if sum(d) > 0]
    print(f"  F5: mech_f local={[f'{v:.0f}' for v in mf[:6]]} · cloud={[f'{v:.0f}' for v in mf[6:]]}")
    print(f"  F5: excluded per cell={dict(n_excl)} (total {sum(n_excl.values())} of the "
          f"{len(F.EXCLUDED)} in the manifest; the rest are in cells outside F5)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT, help="output directory (default: the paper's figures)")
    OUT = ap.parse_args().out
    os.makedirs(OUT, exist_ok=True)
    print(f"  {F.describe()} -> {OUT}")
    f3(); f4(); f5()
    print(f"  saved to {OUT}/ (PDF for LaTeX, PNG for checking)")
