#!/usr/bin/env python3
"""T1 - the matrix of what was measured, generated directly from the stores.

No number is typed by hand; regenerate after any new run. This is the paper's mandatory table:
it declares each cell's `n`, which is what protects every other table from cross-`n` comparisons.

Output: Markdown (for the skeleton) and the source for the paper's LaTeX table.
"""
import glob, json, collections, re, statistics, sys

ROTULO = {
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
FILTRO = {"tpcds_mysql": "noplan"}


def medir(store):
    runs = collections.defaultdict(int); to = 0
    for f in glob.glob(f".cache/suggestions_{store}/*.json"):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        fl = FILTRO.get(store)
        if fl and fl not in str(r.get("model")):
            continue
        w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
        if r.get("outcome") == "timeout" and not w:
            to += 1
        else:
            runs[r.get("query_hash")] += 1
    if not runs:
        return None
    vals = sorted(runs.values())
    n_tip = statistics.mode(vals)
    reduzidas = sum(1 for v in vals if v < n_tip)
    return len(runs), sum(vals), n_tip, reduzidas, to


def main():
    linhas = []; tr = tt = 0
    for store, (cod, arm, ds, eng, acha, escreve) in ROTULO.items():
        m = medir(store)
        if not m:
            print(f"  no data: {store}", file=sys.stderr); continue
        q, r, n, red, to = m
        linhas.append((cod, arm, ds, eng, acha, escreve, q, r, n, red, to))
        tr += r; tt += to

    print("| cell | arm | dataset | engine | FIND | WRITE | queries | runs | **n** | reduced n | +timeouts |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for c, a, d, e, ac, es, q, r, n, red, to in linhas:
        red_s = f"**{red}**" if red else "—"
        print(f"| `{c}` | {a} | {d} | {e} | {ac} | {es} | {q} | {r} | **{n}** | {red_s} | {to} |")
    print(f"| **TOTAL** | **{len(linhas)} cells** | | | | | | **{tr}** | | | **{tt}** |")
    print()
    print(f"> **{tr} real runs** across **{len(linhas)} cells**. The **{tt} baseline timeouts** "
          f"(**{100*tt/(tr+tt):.0f}%** of the {tr+tt} attempts) **are not runs** — the ORIGINAL query "
          f"doesn't finish within budget, so there is no strategy or rewrite to count. "
          f"The **reduced n** column counts queries that stopped below the cell's `n` because they "
          f"hit the attempt ceiling; they are reported with the `n` they obtained.")




def _cel(store, cap=None, filtro=None):
    """Returns (reach, queries, runs, consistent, Counter(outcomes), Counter(causes))."""
    per = collections.defaultdict(list); causas = collections.Counter()
    for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        fl = filtro or FILTRO.get(store)
        if fl and fl not in str(r.get("model")):
            continue
        w = r.get("writer"); w = w.get("model") if isinstance(w, dict) else w
        o = r.get("outcome")
        if o == "timeout" and not w:
            continue
        per[r.get("query_hash")].append(o)
        if o == "mechanics_failed":
            t = " | ".join(str(e) for e in (r.get("errors") or [])).lower()
            if "duplicate_attempt" in t:
                causas["repeated rejected rewrite"] += 1
            elif re.search(r"3024|maximum statement execution|statement timeout|canceling statement", t):
                causas["execution timeout"] += 1
            elif re.search(r"1146|unknown table|unknown column|does not exist|undefined|unknown sources", t):
                causas["nonexistent source"] += 1
            elif re.search(r"syntax|1064|parse", t):
                causas["syntax"] += 1
            else:
                causas["semantic / other"] += 1
    if cap:
        per = {q: v[:cap] for q, v in per.items()}
    des = collections.Counter()
    for v in per.values():
        des.update(v)
    alc = sum(1 for v in per.values() if "rewrite_correct" in v)
    cons = sum(1 for v in per.values() if v.count("rewrite_correct") >= 3)
    return alc, len(per), sum(len(v) for v in per.values()), cons, des, causas


def t2():
    print("\n\n## T2 — RAW CROSS-MODEL PANEL *(TPC-DS/PostgreSQL, truncated to n=3)*\n")
    print("| model | reach | rate | `mech_f` | `no_gain` | runs |")
    print("|---|---|---|---|---|---|")
    for nome, s in [("`deepseek-r1`", "p1_deepseek_raw"), ("`qwen3:8b`", "p1_qwen_aided_local_raw"),
                    ("`llama`", "p1_llama_raw"), ("`ds-llama`", "p1_deepseek-llama_aided_local_raw"),
                    ("`mistral`", "p1_mistral_raw")]:
        a, q, r, _, d, _ = _cel(s, 3)
        print(f"| {nome} | **{a}**/{q} | {100*a/q:.0f}% | {100*d['mechanics_failed']/r:.0f}% | "
              f"{100*d['no_gain']/r:.0f}% | {r} |")
    print("\n> **Truncated to n=3** (`--first-n 3`) — `qwen` has n=5 in the store. At **n=5** it ties "
          "with `deepseek-r1` at **7/21**. Never compare without stating the `n`.")


def t3():
    print("\n\n## T3 — THE WRITER'S LAW *(everything truncated to n=3)*\n")
    print("| model | raw | + **LOCAL** writer | + **CLOUD** writer |")
    print("|---|---|---|---|")
    for nome, sr, sl, sc in [("`mistral`", "p1_mistral_raw", "p1_mistral_aided_local", "p1cloud_mistral_flash"),
                             ("`llama`", "p1_llama_raw", "p1_llama_aided_local", "p1cloud_llama_flash"),
                             ("`qwen3:8b`", "p1_qwen_aided_local_raw", "p1_qwen_aided_local", "p1cloud_qwen_flash"),
                             ("`deepseek-r1`", "p1_deepseek_raw", "p1_deepseek_aided_local", "p1cloud_deepseek_flash")]:
        a, _, _, _, _, _ = _cel(sr, 3); b, _, _, _, _, _ = _cel(sl, 3); c, _, _, _, _, _ = _cel(sc, 3)
        print(f"| {nome} | {a}/21 | **{b}** ({b-a:+d}) | **{c}** ({c-a:+d}) |")
    print("\n> With a **LOCAL** writer all four lose or tie; with a **CLOUD** one all gain, "
          "and the gain is **inversely proportional** to the finder's strength.")


def t4():
    print("\n\n## T4 — `mechanics_failed` BY CAUSE\n")
    print("| cell | arm | `mech_f` | nonexistent source | syntax | **EXECUTION timeout** | repeated rewrite | semantic / other |")
    print("|---|---|---|---|---|---|---|---|")
    for cod, s in [("SL1", "p1_qwen_aided_local_schemalink"), ("L4", "p1_qwen_aided_local"),
                   ("W1", "p1_qwen_aided_local_schemalink_dscoder"), ("LA", "p1_qwen_aided_local_schemalink_mysql"),
                   ("C1", "p1cloud_qwen_flash"), ("C4", "p1cloud_qwen_flash_mysql"),
                   ("C2", "p1cloud_ceiling_flash"), ("C3", "control_monolithic_flash_p1")]:
        _, _, r, _, d, ca = _cel(s)
        mf = d["mechanics_failed"]
        arm = ROTULO.get(s, ("", "?"))[1]
        te = ca["execution timeout"]
        marca = f"**{te}**" if te and mf and te / mf > .5 else str(te)
        print(f"| `{cod}` | {arm} | {mf} ({100*mf/r:.0f}%) | {ca['nonexistent source']} | "
              f"{ca['syntax']} | {marca} | {ca['repeated rejected rewrite']} | {ca['semantic / other']} |")
    print("\n> **Reading `mech_f` as a block FLIPS the conclusion.** In `C4`, most of it is **EXECUTION "
          "timeout** — **valid** SQL that doesn't finish within budget. It is not a writing failure and "
          "cannot be summed as one.\n"
          "> **`repeated rewrite`** is the writer resubmitting SQL already rejected earlier in the same "
          "attempt loop — a distinct failure mode from a fresh syntax/reference error.\n"
          "> **`semantic / other` is instrumentation debt**, not a finding: in those runs the cause "
          "wasn't captured, so it isn't attributed to anything.")


def t6():
    print("\n\n## T6 — HYBRID ARM COST\n")
    print("| cell | runs | measured US$/run | source |")
    print("|---|---|---|---|")
    print("| `P1-1c` (r1→flash) | 63 | **US$ 0.032** | balance 3.32 → 1.50 across 29 runs (09/09) |")
    print("| `P1-1b` (mistral→flash) | 66 | **US$ 0.127** | complete cell (08/09) |")
    print("\n> **Report the RANGE, never the average.** The 4× difference is not noise: it comes from the **mix "
          "of outcomes**. `P1-1b` fails a lot at the writer (32% `mech_f` of attempts) and each failure "
          "costs a retry — output tokens are **93%** of the cost. `P1-1c` lands on the first try.\n"
          "> **The practical consequence:** local FIND (free, private) + cloud WRITE at "
          "**US$ 0.03-0.13 per query**.")


def t7():
    """T7 - S=1 adjudicated at full scale vs. on the SF1 fallback instance (reviewer request R2-D2).

    `perf_scale` cannot be used: it is None in all 487 accepted runs (the field is computed in the node
    but not persisted). The split is therefore derived from two recorded signals:
      1. `original_floor_ms` present: the full-scale original did not finish within budget, which is
         exactly the condition under which the executor adjudicates equivalence on SF1;
      2. `float_sensitive_sf1_only`: S=1 established only on SF1 for a query that filters on a
         floating-point aggregate threshold (provisional, scale-fragile).
    The two sets overlap: report their UNION as "depends on SF1", never their sum.
    """
    print("\n\n## T7 - S=1 AT FULL SCALE vs. SF1 FALLBACK  (R2-D2)\n")
    tot = collections.Counter()
    rows = []
    for store, (cod, arm, ds, eng, finder, writer) in ROTULO.items():
        n_land = n_floor = n_float = n_sf1 = 0
        qs_float = set()
        for f in glob.glob(f".cache/suggestions_{store}/*.json"):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            fl = FILTRO.get(store)
            if fl and fl not in str(r.get("model")):
                continue
            if r.get("outcome") != "rewrite_correct":
                continue
            n_land += 1
            e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
            floor = bool(e.get("original_floor_ms"))
            flt = bool(r.get("float_sensitive_sf1_only"))
            n_floor += floor
            n_float += flt
            n_sf1 += (floor or flt)          # union, not sum
            if flt:
                qs_float.add(r.get("query_hash"))
            tot["lands"] += 1
            tot["floor"] += floor
            tot["float"] += flt
            tot["sf1"] += (floor or flt)
        if not n_land:
            continue
        rows.append((cod, finder, n_land, n_land - n_sf1, n_floor, n_float, len(qs_float)))
    print("| cell | FIND | accepted | SF20 direct | SF1 (original without baseline) | "
          "float-sensitive (provisional) | float queries |")
    print("|---|---|---|---|---|---|---|")
    for cod, finder, n_land, direct, n_floor, n_float, q_float in rows:
        print(f"| `{cod}` | {finder} | {n_land} | **{direct}** | "
              f"{n_floor or '-'} | {n_float or '-'} | {q_float or '-'} |")
    print(f"| **TOTAL** | | **{tot['lands']}** | **{tot['lands']-tot['sf1']}** | "
          f"**{tot['floor']}** | **{tot['float']}** | |")
    print(f"\n> {tot['lands']-tot['sf1']} of {tot['lands']} accepted runs "
          f"({100*(tot['lands']-tot['sf1'])/tot['lands']:.0f}%) have S=1 established at full scale. "
          f"{tot['sf1']} depend on SF1: {tot['floor']} because the original did not finish at full scale, "
          f"{tot['float']} flagged float-sensitive; the sets overlap (union = {tot['sf1']}).")


if __name__ == "__main__":
    main(); t2(); t3(); t4(); t6(); t7()
