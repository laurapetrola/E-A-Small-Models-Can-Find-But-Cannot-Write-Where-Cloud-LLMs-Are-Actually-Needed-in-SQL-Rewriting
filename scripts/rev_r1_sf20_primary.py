"""R1/R2-D2 — PRIMARY P1 numbers restricted to the lands adjudicated at FULL SF20.

Reads only the stores (`.cache/suggestions_*`). No database, no LLM, no server.

"Full-scale" criterion (EDBT'27 revision, 2026-12-13):
  - TPC-DS: `rewrite_correct` land WITHOUT `original_floor_ms`, WITHOUT `float_sensitive_sf1_only` AND
    WITHOUT `perf_scale == "SF1"` (the executor's performance fallback times BOTH sides on SF1 when
    SF20 shows no gain; the earlier criterion let those runs pass as SF20).
  - IMDb: ALWAYS full scale. In the JOB cells `VERIFY_DB_URI` is the SAME `DB_URI` (same complete
    instance, larger budget), so an "SF1 fallback" there does not switch instances.
The others depended on the SF1 instance (equivalence, timing, or both).
Frame F1 (2026-12-22): exclusions and reclassifications come ONLY from the manifest
`documentation/experiments/revision_edbt27/f1_exclusions.json`, through `f1_frame` — 40 lands excluded
(q25 vacuous/non-equivalent on SF1) and the six pre-`perf_scale` runs with SF1-range runtimes counted
as SF1-dependent. `P1_FRAME=base` reproduces the pre-revalidation base (487 lands).

Per cell:
  - total coverage    = queries with ≥1 land (any scale)       / queries in the cell
  - SF20 coverage     = queries with ≥1 land at full SF20      / queries in the cell
  - acceptance        = lands / runs (total and SF20)
  - total gain        = median [IQR] of top-level `improvement_pct` over ALL lands — this is the number
                        that P1 reported (on lands with a floor it is the lower bound, not a measured gain)
  - SF20 gain         = median [IQR] of `metrics.execution_time.improvement_pct` only on full-SF20 lands

Denominators as in T1/T7: baseline timeouts with no writer are NOT runs; no truncation to n=3 (it is the
same base as the 487 lands of T7).
"""
import collections, glob, json, statistics as st, sys

sys.path.insert(0, "scripts")
from gen_table_T1 import CELLS, STORE_FILTER  # noqa: E402
import f1_frame as F  # noqa: E402


def pct(v, q):
    v = sorted(v); k = (len(v) - 1) * q; f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)


def fmt(v):
    if not v:
        return "—"
    if len(v) == 1:
        return f"{v[0]:.1f}% (n=1)"
    return f"{st.median(v):.1f}% [{pct(v, .25):.1f}–{pct(v, .75):.1f}] (n={len(v)})"


def full_scale(r, e, ds, path=None):
    """True if the land was adjudicated AND timed on the complete instance (see module docstring).
    The rule lives in `f1_frame.full_scale` (it includes the pre-logging reclassification)."""
    return F.full_scale(r, ds, path)


def main():
    print("| cell | arm | dataset | engine | FIND | WRITE | queries | runs | total coverage | "
          "**SF20 coverage** | total lands | **SF20 lands** | total gain (all lands) | "
          "**full-SF20 gain** |")
    print("|" + "---|" * 14)
    T = collections.Counter(); gall, g20 = [], []
    for store, (cell, arm, ds, eng, finder, writer) in CELLS.items():
        q_all, q20, qs = set(), set(), set(); runs = l_all = l20 = 0; ga, gs = [], []
        for f in glob.glob(f".cache/suggestions_{store}/*.json"):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            fl = STORE_FILTER.get(store)
            if fl and fl not in str(r.get("model")):
                continue
            w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
            if r.get("outcome") == "timeout" and not w:
                continue
            h = r.get("query_hash"); qs.add(h); runs += 1
            if not F.accepted(r, f):
                continue
            e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
            l_all += 1; q_all.add(h)
            if r.get("improvement_pct") is not None:
                ga.append(r["improvement_pct"])
            if full_scale(r, e, ds, f):
                l20 += 1; q20.add(h)
                if e.get("improvement_pct") is not None:
                    gs.append(e["improvement_pct"])
        if not qs:
            continue
        T["q"] += len(qs); T["runs"] += runs; T["la"] += l_all; T["l20"] += l20
        T["ca"] += len(q_all); T["c20"] += len(q20); gall += ga; g20 += gs
        print(f"| `{cell}` | {arm} | {ds} | {eng} | {finder} | {writer} | {len(qs)} | {runs} | "
              f"{len(q_all)}/{len(qs)} | **{len(q20)}/{len(qs)}** | {l_all} | **{l20}** | {fmt(ga)} | "
              f"**{fmt(gs)}** |")
    print(f"| **TOTAL** | | | | | | {T['q']} | {T['runs']} | {T['ca']}/{T['q']} | "
          f"**{T['c20']}/{T['q']}** | {T['la']} | **{T['l20']}** | {fmt(gall)} | **{fmt(g20)}** |")
    print(f"\nlands: {T['la']} · full scale: {T['l20']} · SF1-dependent: {T['la'] - T['l20']} · "
          f"full-scale cell-query pairs: {T['c20']}/{T['q']} · full-scale gain: {fmt(g20)}")
    print(f"cell-query pairs with >=1 land (no truncation): {T['ca']}/{T['q']} · gain over all lands: "
          f"{fmt(gall)} · {F.describe()}")
    return {"T": dict(T), "gall": gall, "g20": g20}


if __name__ == "__main__":
    main()
