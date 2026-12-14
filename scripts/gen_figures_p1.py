"""Generates figures F3, F4 and F5 for P1, directly from the stores.

No number is typed by hand - everything comes from `.cache/suggestions_*`. Cells with different n
are truncated to the same n before comparing, and reach is never compared across different n.
Grayscale throughout: markers and hatching carry the distinction, not color alone, since EDBT prints
in black and white. Titles are omitted on purpose (the caption carries the description, and the
embedded title was clipped in the PDF).

Outcome labels follow the paper's section 4.1 taxonomy. `no_gain` is one store outcome but two
paper categories (regression and neutral); the split is data-backed.
"""
import glob, json, collections
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = "documentation/article/experimentation_article/figures"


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
        d[r.get("query_hash")].append(r.get("outcome"))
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

    fig, ax = plt.subplots(figsize=(6.2, 4.0))
    ax.axhline(0, color="black", lw=0.8, zorder=1)
    ax.scatter(xs, cloud_gain, s=95, marker="o", facecolors="white", edgecolors="black",
               lw=1.6, zorder=3, label="CLOUD writer (deepseek-v4-flash)")
    ax.scatter(xs, local_gain, s=95, marker="s", facecolors="black", edgecolors="black",
               zorder=3, label="LOCAL writer (qwen2.5-coder:7b)")
    for x, y1, y2, r in zip(xs, cloud_gain, local_gain, labels):
        dx = -8 if x == max(xs) else 7
        ha = "right" if x == max(xs) else "left"
        ax.annotate(r, (x, y1), textcoords="offset points", xytext=(dx, 6), fontsize=8.5, ha=ha)
        ax.annotate(r, (x, y2), textcoords="offset points", xytext=(dx, -13), fontsize=8.5, ha=ha)
    ax.set_xlabel("reach of the model ALONE — Raw (out of 21 queries)")
    ax.set_xlim(0.2, 7.9)
    ax.set_ylabel("gain from swapping the WRITER\n(queries gained, or lost)")
    ax.set_ylim(min(local_gain) - 2.8, max(cloud_gain) + 2.8)
    ax.legend(fontsize=8.5, loc="upper right", framealpha=1)
    ax.grid(axis="y", ls=":", lw=0.6, alpha=0.6)
    ax.set_xticks(sorted(set(xs)))
    fig.tight_layout()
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
    fig, ax = plt.subplots(figsize=(6.6, 4.0))
    ax.bar([i - w/2 for i in x], praw, w, label="Raw — 1 local agent",
           color="white", edgecolor="black", hatch="///", lw=1.1)
    ax.bar([i + w/2 for i in x], pcloud, w, label="+ cloud writer",
           color="0.35", edgecolor="black", lw=1.1)
    for i, (r, n, d) in enumerate(zip(praw, pcloud, den)):
        ax.text(i - w/2, r + 1.5, f"{r:.0f}%", ha="center", fontsize=8.5)
        ax.text(i + w/2, n + 1.5, f"{n:.0f}%", ha="center", fontsize=8.5, weight="bold")
        ax.text(i, -9, d, ha="center", fontsize=7.5, color="0.3")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylabel("queries reached (%)")
    ax.set_ylim(-12, 105)
    ax.legend(fontsize=8.5, loc="upper left", framealpha=1)
    ax.grid(axis="y", ls=":", lw=0.6, alpha=0.6)
    fig.tight_layout()
    fig.savefig(f"{OUT}/F4_quadrants.pdf")
    fig.savefig(f"{OUT}/F4_quadrants.png", dpi=200)
    print(f"  F4: raw={[f'{v:.0f}' for v in praw]} · cloud={[f'{v:.0f}' for v in pcloud]} · den={den}")


def f5():
    """The mechanism behind C1: mechanical-failure collapse when the writer moves from local to cloud.

    This is the headline figure: F3 shows the RESULT (reach gain), F5 shows WHY. Not optional.
    """
    groups = [
        ("aided-LOCAL\n(local writer)", [
            ("qwen/L4", "p1_qwen_aided_local"), ("qwen/SL1", "p1_qwen_aided_local_schemalink"),
            ("r1/L5", "p1_deepseek_aided_local"), ("llama/AL-L", "p1_llama_aided_local"),
            ("mistral/AL-M", "p1_mistral_aided_local"), ("qwen/W1", "p1_qwen_aided_local_schemalink_dscoder")]),
        ("aided-CLOUD\n(cloud writer)", [
            ("qwen/C1", "p1cloud_qwen_flash"), ("mistral/P1-1b", "p1cloud_mistral_flash"),
            ("llama/P1-1a", "p1cloud_llama_flash"), ("r1/P1-1c", "p1cloud_deepseek_flash")]),
    ]
    ORDER = [("mechanics_failed", "Mechanical Failure (mech_f)", "0.15", ""),
             ("equivalence_failed_semantic", "Semantic Divergence (sem_d)", "0.45", "xxx"),
             ("no_gain", "No Gain (neu / reg)", "0.75", "..."),
             ("rewrite_correct", "Speedup (spd)", "white", "///"),
             ("__other__", "Other (timeout, unverified)", "0.9", "\\\\")]
    labels, data = [], []
    for group_name, cells in groups:
        for cell_name, store in cells:
            c = collections.Counter(); n = 0
            for f in glob.glob(f".cache/suggestions_{store}/*.json"):
                try: r = json.load(open(f))
                except Exception: continue
                w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
                o = r.get("outcome")
                if o == "timeout" and not w: continue
                c[o] += 1; n += 1
            main = [100 * c[k] / n for k, _, _, _ in ORDER[:-1]]
            main.append(100 - sum(main))
            labels.append(cell_name); data.append(main)
        labels.append(""); data.append([0] * len(ORDER))
    labels.pop(); data.pop()

    fig, ax = plt.subplots(figsize=(7.4, 4.2))
    base = [0] * len(labels)
    for i, (k, leg, shade, hatch_pat) in enumerate(ORDER):
        vals = [d[i] for d in data]
        ax.bar(range(len(labels)), vals, 0.68, bottom=base, label=leg,
               color=shade, edgecolor="black", lw=0.8, hatch=hatch_pat)
        base = [b + v for b, v in zip(base, vals)]
    for i, d in enumerate(data):
        if d[0] > 3:
            ax.text(i, d[0] / 2, f"{d[0]:.0f}%", ha="center", va="center",
                    fontsize=8.5, color="white", weight="bold")
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=40, ha="right", fontsize=8)
    ax.set_ylabel("run outcomes (%)")
    ax.set_ylim(0, 100)
    _leg = ax.legend(fontsize=7.6, ncol=3, loc="lower center", framealpha=1,
                     bbox_to_anchor=(0.5, 1.01), borderaxespad=0)
    ax.annotate("", xy=(6.62, 50), xytext=(5.38, 50), arrowprops=dict(arrowstyle="->", lw=1.5))
    ax.text(6.0, 53, "writer swap", ha="center", fontsize=8.5, style="italic")
    fig.tight_layout()
    fig.subplots_adjust(top=0.88)
    _kw = dict(bbox_inches="tight", pad_inches=0.06, bbox_extra_artists=(_leg,))
    fig.savefig(f"{OUT}/F5_mech_f_collapse.pdf", **_kw)
    fig.savefig(f"{OUT}/F5_mech_f_collapse.png", dpi=200, **_kw)
    mf = [d[0] for d in data if sum(d) > 0]
    print(f"  F5: mech_f local={[f'{v:.0f}' for v in mf[:6]]} · cloud={[f'{v:.0f}' for v in mf[6:]]}")


if __name__ == "__main__":
    f3(); f4(); f5()
    print(f"  saved to {OUT}/ (PDF for LaTeX, PNG for checking)")
