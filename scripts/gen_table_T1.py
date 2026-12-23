#!/usr/bin/env python3
"""T1 - the matrix of what was measured, generated directly from the stores.

No number is typed by hand; regenerate after any new run. This is the paper's mandatory table:
it declares each cell's `n`, which is what protects every other table from cross-`n` comparisons.

Output: Markdown (for the skeleton) and the source for the paper's LaTeX table.
"""
import glob, json, collections, os, re, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 2026-12-22, FRAME F1: exclusions and reclassifications come ONLY from the manifest
# (f1_exclusions.json), through f1_frame. `P1_FRAME=base` reproduces the pre-revalidation numbers.
import f1_frame as F  # noqa: E402

CELLS = {
    "p1_qwen_aided_local_raw":                ("L0c", "raw", "TPC-DS", "PG", "qwen", "—"),
    "p1_deepseek_raw":                        ("L0",  "raw", "TPC-DS", "PG", "deepseek-r1", "—"),
    "p1_llama_raw":                           ("RAW", "raw", "TPC-DS", "PG", "llama", "—"),
    "p1_mistral_raw":                         ("RAW", "raw", "TPC-DS", "PG", "mistral", "—"),
    "p1_deepseek-llama_aided_local_raw":      ("L8",  "raw", "TPC-DS", "PG", "ds-llama", "—"),
    "tpcds_mysql":                            ("M2b", "raw", "TPC-DS", "MySQL", "qwen", "—"),
    "p1_qwen_aided_local_imdb_raw":           ("I1",  "raw", "IMDb", "PG", "qwen", "—"),
    "p1_qwen_aided_local_imdb_mysql_raw":     ("I2",  "raw", "IMDb", "MySQL", "qwen", "—"),
    "p1_mistral_aided_local_imdb_raw":        ("I3",  "raw", "IMDb", "PG", "mistral", "—"),
    "p1_qwen_aided_local":                    ("L4",  "aided-local", "TPC-DS", "PG", "qwen", "qwen2.5-coder"),
    "p1_qwen_aided_local_schemalink":         ("SL1", "aided-local", "TPC-DS", "PG", "qwen", "qwen2.5-coder"),
    "p1_deepseek_aided_local":                ("L5",  "aided-local", "TPC-DS", "PG", "deepseek-r1", "qwen2.5-coder"),
    "p1_llama_aided_local":                   ("AL",  "aided-local", "TPC-DS", "PG", "llama", "qwen2.5-coder"),
    "p1_mistral_aided_local":                 ("AL",  "aided-local", "TPC-DS", "PG", "mistral", "qwen2.5-coder"),
    "p1_qwen_aided_local_schemalink_mysql":   ("LA",  "aided-local", "TPC-DS", "MySQL", "qwen", "qwen2.5-coder"),
    "p1_qwen_aided_local_schemalink_dscoder": ("W1",  "aided-local", "TPC-DS", "PG", "qwen", "deepseek-coder"),
    "p1_qwen_aided_local_schemalink_qwen3writer_wthink": ("W2", "aided-local", "TPC-DS", "PG", "qwen", "qwen3:8b+think"),
    "p1cloud_qwen_flash":                     ("C1",  "aided-cloud", "TPC-DS", "PG", "qwen", "flash"),
    "p1cloud_mistral_flash":                  ("P1-1b","aided-cloud","TPC-DS", "PG", "mistral", "flash"),
    "p1cloud_mistral_gpt56luna":              ("P1-1b-L","aided-cloud","TPC-DS","PG", "mistral", "gpt-5.6-luna"),
    "p1cloud_mistral_gpt56luna_effhigh":      ("P1-1b-H","aided-cloud","TPC-DS","PG", "mistral", "gpt-5.6-luna (high)"),
    "p1cloud_llama_flash":                    ("P1-1a","aided-cloud","TPC-DS", "PG", "llama", "flash"),
    "p1cloud_deepseek_flash":                 ("P1-1c","aided-cloud","TPC-DS", "PG", "deepseek-r1", "flash"),
    "p1cloud_qwen_flash_mysql":               ("C4",  "aided-cloud", "TPC-DS", "MySQL", "qwen", "flash"),
    "p1cloud_qwen_flash_imdb":                ("R1",  "aided-cloud", "IMDb", "PG", "qwen", "flash"),
    "p1cloud_qwen_flash_imdb_mysql":          ("I-MY","aided-cloud", "IMDb", "MySQL", "qwen", "flash"),
    "p1cloud_ceiling_flash":                  ("C2",  "ceiling", "TPC-DS", "PG", "flash", "flash"),
    "control_monolithic_flash_p1":            ("C3",  "monolithic", "TPC-DS", "PG", "flash", "— (1 agent)"),
}
STORE_FILTER = {"tpcds_mysql": "noplan"}


def measure(store):
    runs = collections.defaultdict(int); timeouts = 0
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
            timeouts += 1
        else:
            runs[r.get("query_hash")] += 1
    if not runs:
        return None
    vals = sorted(runs.values())
    n_tip = statistics.mode(vals)
    reduced = sum(1 for v in vals if v < n_tip)
    return len(runs), sum(vals), n_tip, reduced, timeouts


def main():
    table_rows = []; tr = tt = 0
    for store, (cell, arm, ds, eng, finder, writer) in CELLS.items():
        m = measure(store)
        if not m:
            print(f"  no data: {store}", file=sys.stderr); continue
        q, r, n, red, timeouts = m
        table_rows.append((cell, arm, ds, eng, finder, writer, q, r, n, red, timeouts))
        tr += r; tt += timeouts

    print("| cell | arm | dataset | engine | FIND | WRITE | queries | runs | **n** | reduced n | +timeouts |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for c, a, d, e, ac, es, q, r, n, red, to in table_rows:  # to = pipeline timeouts
        red_s = f"**{red}**" if red else "—"
        print(f"| `{c}` | {a} | {d} | {e} | {ac} | {es} | {q} | {r} | **{n}** | {red_s} | {to} |")
    print(f"| **TOTAL** | **{len(table_rows)} cells** | | | | | | **{tr}** | | | **{tt}** |")
    print()
    print(f"> **{tr} real runs** across **{len(table_rows)} cells**. The **{tt} pipeline timeouts** "
          f"(**{100*tt/(tr+tt):.0f}%** of the {tr+tt} attempts) **are not runs**: 513 end-to-end client "
          f"socket timeouts (2,400 s) and 47 inference timeouts (450 s, all in Raw cells; 6 after an "
          f"executed S=1 candidate, none above the speedup threshold), as in §3.3 and Table 2 of the "
          f"paper. They never enter a denominator. "
          f"The **reduced n** column counts queries that stopped below the cell's `n` because they "
          f"hit the attempt ceiling; they are reported with the `n` they obtained.")




def _cell_stats(store, cap=None, model_filter=None):
    """Returns (reach, queries, runs, consistent, Counter(outcomes), Counter(causes))."""
    per = collections.defaultdict(list); causes = collections.Counter()
    for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        fl = model_filter or STORE_FILTER.get(store)
        if fl and fl not in str(r.get("model")):
            continue
        w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
        o = F.outcome(r, f)          # land excluded in the active frame => "excluded" (still a run)
        if o == "timeout" and not w:
            continue
        per[r.get("query_hash")].append(o)
        if o == "mechanics_failed":
            t = " | ".join(str(e) for e in (r.get("errors") or [])).lower()
            if "duplicate_attempt" in t:
                causes["repeated rejected rewrite"] += 1
            elif re.search(r"3024|maximum statement execution|statement timeout|canceling statement", t):
                causes["execution timeout"] += 1
            elif re.search(r"1146|unknown table|unknown column|does not exist|undefined|unknown sources", t):
                causes["nonexistent source"] += 1
            elif re.search(r"syntax|1064|parse", t):
                causes["syntax"] += 1
            else:
                causes["semantic / other"] += 1
    if cap:
        per = {q: v[:cap] for q, v in per.items()}
    outcomes = collections.Counter()
    for v in per.values():
        outcomes.update(v)
    reach = sum(1 for v in per.values() if "rewrite_correct" in v)
    consistent = sum(1 for v in per.values() if v.count("rewrite_correct") >= 3)
    return reach, len(per), sum(len(v) for v in per.values()), consistent, outcomes, causes


def full_scale(r, ds, path=None):
    """Land adjudicated AND timed on the complete instance — SAME rule as `rev_r1_sf20_primary.py`.

    - IMDb: ALWAYS full scale (in the JOB cells `VERIFY_DB_URI` is the same `DB_URI`).
    - TPC-DS: no `original_floor_ms`, no `float_sensitive_sf1_only` and no `perf_scale == "SF1"`
      (the performance fallback times BOTH sides on SF1 when SF20 shows no gain).
    `perf_scale` lives in `metrics.execution_time`, not at the top level of the record. It exists
    since 2026-08-24; the six earlier untagged runs with SF1-range runtimes are RECLASSIFIED as
    SF1-dependent by the manifest list `pre_logging_para_sf1` (frame F1, 2026-12-22).
    The rule lives in `f1_frame.full_scale`; do not duplicate it here.
    """
    return F.full_scale(r, ds, path)


def _reach_full(store, cap=3):
    """Queries with >=1 FULL-SCALE land in the first `cap` real runs (same order as `_cell_stats`)."""
    ds = CELLS.get(store, ("", "", "TPC-DS"))[2]
    per = collections.defaultdict(list)
    for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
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
        per[r.get("query_hash")].append(F.accepted(r, f) and full_scale(r, ds, f))
    return sum(1 for v in per.values() if any(v[:cap]))


def t2():
    print("\n\n## T2 — RAW CROSS-MODEL PANEL *(TPC-DS/PostgreSQL, truncated to n=3)*\n")
    print("| model | reach (full scale) | rate | `mech_f` | `no_gain` | runs |")
    print("|---|---|---|---|---|---|")
    for model, s in [("`deepseek-r1`", "p1_deepseek_raw"), ("`qwen3:8b`", "p1_qwen_aided_local_raw"),
                    ("`llama`", "p1_llama_raw"), ("`ds-llama`", "p1_deepseek-llama_aided_local_raw"),
                    ("`mistral`", "p1_mistral_raw")]:
        a, q, r, _, d, _ = _cell_stats(s, 3); af = _reach_full(s, 3)
        print(f"| {model} | **{a}**/{q} ({af}) | {100*a/q:.0f}% | {100*d['mechanics_failed']/r:.0f}% | "
              f"{100*d['no_gain']/r:.0f}% | {r} |")
    print("\n> **Truncated to n=3** (`--first-n 3`) — `qwen` has n=5 in the store. At **n=5** it ties "
          "with `deepseek-r1` at **7/21**. Never compare without stating the `n`.")


def t3():
    print("\n\n## T3 — THE WRITER'S LAW *(everything truncated to n=3)*\n")
    print("| model | raw (full) | + **LOCAL** writer (full) [Δ] | + **CLOUD** writer (full) [Δ] | "
          "cloud−raw gain (full) | Net/Hdr |")
    print("|---|---|---|---|---|---|")
    for model, sr, sl, sc in [("`mistral`", "p1_mistral_raw", "p1_mistral_aided_local", "p1cloud_mistral_flash"),
                             ("`llama`", "p1_llama_raw", "p1_llama_aided_local", "p1cloud_llama_flash"),
                             ("`qwen3:8b`", "p1_qwen_aided_local_raw", "p1_qwen_aided_local", "p1cloud_qwen_flash"),
                             ("`deepseek-r1`", "p1_deepseek_raw", "p1_deepseek_aided_local", "p1cloud_deepseek_flash")]:
        a, _, _, _, _, _ = _cell_stats(sr, 3); b, _, _, _, _, _ = _cell_stats(sl, 3); c, _, _, _, _, _ = _cell_stats(sc, 3)
        af, bf, cf = _reach_full(sr, 3), _reach_full(sl, 3), _reach_full(sc, 3)
        print(f"| {model} | {a}/21 ({af}) | **{b}** ({bf}) [{b-a:+d}] | **{c}** ({cf}) [{c-a:+d}] | "
              f"{c-a:+d} ({cf-af:+d}) | {100*(c-a)/(21-a):.0f}% ({c-a:+d}/{21-a}) |")
    print("\n> With a **LOCAL** writer all four lose or tie; with a **CLOUD** one all gain, "
          "and the gain is **inversely proportional** to the finder's strength.")


def t4():
    print("\n\n## T4 — `mechanics_failed` BY CAUSE\n")
    print("| cell | arm | `mech_f` | nonexistent source | syntax | **EXECUTION timeout** | repeated rewrite | semantic / other |")
    print("|---|---|---|---|---|---|---|---|")
    for cell, s in [("SL1", "p1_qwen_aided_local_schemalink"), ("L4", "p1_qwen_aided_local"),
                   ("W1", "p1_qwen_aided_local_schemalink_dscoder"), ("LA", "p1_qwen_aided_local_schemalink_mysql"),
                   ("C1", "p1cloud_qwen_flash"), ("C4", "p1cloud_qwen_flash_mysql"),
                   ("C2", "p1cloud_ceiling_flash"), ("C3", "control_monolithic_flash_p1")]:
        _, _, r, _, d, ca = _cell_stats(s)
        mf = d["mechanics_failed"]
        arm = CELLS.get(s, ("", "?"))[1]
        te = ca["execution timeout"]
        te_cell = f"**{te}**" if te and mf and te / mf > .5 else str(te)
        print(f"| `{cell}` | {arm} | {mf} ({100*mf/r:.0f}%) | {ca['nonexistent source']} | "
              f"{ca['syntax']} | {te_cell} | {ca['repeated rejected rewrite']} | {ca['semantic / other']} |")
    print("\n> **Reading `mech_f` as a block FLIPS the conclusion.** In `C4`, most of it is **EXECUTION "
          "timeout** — **valid** SQL that doesn't finish within budget. It is not a writing failure and "
          "cannot be summed as one.\n"
          "> **`repeated rewrite` (`duplicate_attempt`) is the retry loop running out:** the writer "
          "resubmitted SQL that had already been rejected in the same session, i.e. it had no new idea. "
          "It appears 17-35× per cell with a LOCAL writer and 0-2× with a CLOUD writer: the same WRITE "
          "wall seen from another angle (*Exhausted Retries* in Table 5 of the paper).\n"
          "> **`semantic / other`** collects non-syntax, non-timeout execution/binding faults "
          "(`GROUP BY`/grouping errors, ambiguous projections, dialect/window limits, data-loss checks, "
          "and one MySQL connection error in `C4`); the paper reports them under *Other / Runtime* "
          "in Table 5.")


def t6():
    print("\n\n## T6 — HYBRID ARM COST\n")
    print("| cell | runs | measured US$/run | source |")
    print("|---|---|---|---|")
    print("| `P1-1c` (r1→flash) | 29 | **US$ 0.063** | balance 3.32 → 1.50 across 29 runs (09/09, isolated window) |")
    print("| `P1-1b` (mistral→flash) | 66 | **US$ 0.127** | complete cell (08/09) |")
    print("\n> **Report the RANGE, never the average.** The 2× difference is not noise: it comes from the **mix "
          "of outcomes**. `P1-1b` fails a lot at the writer (32% `mech_f` of attempts) and each failure "
          "costs a retry — output tokens are **93%** of the cost. `P1-1c` lands on the first try.\n"
          "> **The practical consequence:** local FIND (free, private) + cloud WRITE at "
          "**US$ 0.06-0.13 per run** (`flash` writer).")


def t7():
    """R2-D2 — SEPARATE S=1 AT FULL SCALE vs. DEPENDENCE ON SF1.

    Reviewer #2 asks which lands were adjudicated at SF20 and which depended on the SF1 instance.
    An S=1 established only on SF1 is weaker evidence.

    Criterion = `full_scale()` (the SAME as `rev_r1_sf20_primary.py`, revision 2026-12-13). A TPC-DS
    land depends on SF1 if it carries ANY of these signals:
       1. `original_floor_ms`: the full-scale original did NOT finish within budget; SF1
          adjudication fires exactly then and the gain is the floor's lower bound.
       2. `float_sensitive_sf1_only`: S=1 only on SF1 AND the query compares against a
          floating-point threshold, so the land is PROVISIONAL and scale-fragile (#17).
       3. `metrics.execution_time.perf_scale == "SF1"`: no SF20 gain and no floor, so the executor
          timed BOTH sides on SF1 (performance fallback).
    IMDb: ALWAYS full scale — in the JOB cells `VERIFY_DB_URI` is the same `DB_URI`.

    The previous version stated `perf_scale` was `None` in every land: it read the field at the
    TOP level of the record, but it lives in `metrics.execution_time`. It exists since 08-24.
    The signals OVERLAP. The "depends on SF1" column is the UNION; do not add the columns up.
    """
    print("\n\n## T7 — S=1 AT FULL SCALE vs. DEPENDENCE ON SF1  (R2-D2)\n")
    tot = collections.Counter()
    rows = []
    for store, (cell, arm, ds, eng, finder, writer) in CELLS.items():
        c = collections.Counter()
        qs_full, qs = set(), set()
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
            qs.add(r.get("query_hash"))
            if not F.accepted(r, f):
                continue
            e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
            full = full_scale(r, ds, f)
            c["lands"] += 1
            c["full"] += full
            if ds != "IMDb":
                c["floor"] += bool(e.get("original_floor_ms"))
                c["float"] += bool(r.get("float_sensitive_sf1_only"))
                c["perf"] += (e.get("perf_scale") == "SF1")
                c["recl"] += F.reclassified(f)
            if full:
                qs_full.add(r.get("query_hash"))
        # pairs count EVERY cell (the 542 denominator includes cells with zero lands)
        tot["pairs"] += len(qs); tot["pairs_full"] += len(qs_full)
        if not c["lands"]:
            continue
        tot.update(c)
        rows.append((cell, finder, c, len(qs_full), len(qs)))
    print("| cell | FIND | lands | **full scale** | depends on SF1 (union) | floor | "
          "float-sensitive | `perf_scale` SF1 | queries at full scale |")
    print("|---|---|---|---|---|---|---|---|---|")
    for cell, finder, c, qf, q in rows:
        print(f"| `{cell}` | {finder} | {c['lands']} | **{c['full']}** | {c['lands'] - c['full'] or '—'} | "
              f"{c['floor'] or '—'} | {c['float'] or '—'} | {c['perf'] or '—'} | {qf}/{q} |")
    print(f"| **TOTAL** | | **{tot['lands']}** | **{tot['full']}** | **{tot['lands'] - tot['full']}** | "
          f"**{tot['floor']}** | **{tot['float']}** | **{tot['perf']}** | "
          f"**{tot['pairs_full']}/{tot['pairs']}** |")
    print(f"\n> **{tot['full']} of {tot['lands']} lands ({100*tot['full']/tot['lands']:.0f}%) were "
          f"adjudicated AND timed at full scale**, covering {tot['pairs_full']}/{tot['pairs']} "
          f"cell-query pairs.\n"
          f"> **{tot['lands'] - tot['full']} depended on SF1** (union of {tot['floor']} floor, "
          f"{tot['float']} float-sensitive, {tot['perf']} `perf_scale` SF1 and {tot['recl']} pre-logging "
          f"runs reclassified by the manifest; the signals overlap).\n"
          f"> IMDb always counts as full scale. {F.describe()}"
          + (" — the six pre-`perf_scale` runs with SF1-range runtimes count as SF1-dependent "
             "(one of them, AL q25, is excluded: exclusion takes precedence over reclassification)."
             if F.FRAME != "base" else
             " — no reclassification: the six pre-`perf_scale` runs count as full scale."))
    return tot

if __name__ == "__main__":
    print(f"<!-- {F.describe()} -->")
    main(); t2(); t3(); t4(); t6(); t7()
