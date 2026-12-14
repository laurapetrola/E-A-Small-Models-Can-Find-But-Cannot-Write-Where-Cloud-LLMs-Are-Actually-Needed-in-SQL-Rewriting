#!/usr/bin/env python3
"""ARTIFACT MANIFEST - one line per store, stating what it is and whether it goes into the paper.

The CFP for EDBT 2027's EA&B track requires an `Artifacts` section. This manifest accounts for
every store the artifact ships, including the ones outside the paper's cells, so that what was
left out is a declared criterion rather than an open question. Nothing is deleted - the project
rule is move and declare, never delete.

Generated from the stores. Regenerate after any campaign.
"""
import glob, json, collections, re, statistics

INFEASIBILITY = {
    "p1_deepseek_aided_local_imdb_raw":
        "`deepseek-r1` on JOB — **0 runs in 27 attempts**, median inference **15,397 s (4h17)**. "
        "Cited in **T5** and in **C1-b**: this is the measurement that the model doesn't fit the budget.",
    "p1_llama_aided_local_imdb_raw":
        "`llama` on JOB — **4 runs, 19 timeouts**, median **6,330 s (1h46)**. Cited in **T5** and in **C1-b**.",
    "p1_qwen_aided_local_schemalink_reaoff":
        "`LB` (reasoning OFF) — **6 runs in 51 attempts** (0.17 run/h). The cell was CUT on 19/09 "
        "and with it **claim (iv)**. Record of the infeasibility; the limitation is stated in the paper.",
}
EARLIER_ERA = {
    "p1_llama_aided": "`aided` arm with CLOUD writer `pro` — P2 era",
    "p1_llama_aided_fresh0803": "same, *fresh* batch from 03/08 — P2 era",
    "p1_llama_aided_hint": "arm with **injected rules** (`+hint`) — outside the P1 regime",
    "p1_llama_aided_hint_fresh0803": "same, *fresh* batch — outside the P1 regime",
    "p1_qwen_aided_local_PROMPTv1_29ago": "**prompt v1**, superseded on 29/08 — would measure the prompt, not the variable",
    "control_monolithic_flash":
        "monolithic from the OLD era (`+schemalink+cloudfind`, **plan ON**) — this is not the paper's C3, which is "
        "`control_monolithic_flash_p1` (`+noplan`). **Goes in the artifact anyway**: §4.6 cites three "
        "measurements of it in the `q38` counter-example, and a cited store must be checkable. Not counted in the 1849.",
    "ceiling_tpcds_zerogain":
        "ceiling probe with zero gain (01-02/08) — cited in the **P2 paper**, not P1.",
}
FRAGMENTS = {
    "p1_mistral_aided_local_dscoder": "7 runs across 4 queries, abandoned on 25/08 — never became a cell",
    "probe_warmup": "warm-up probe, 1 run",
    "probe_hintparity_q69": "hint-parity probe, 6 runs",
    # Single-run probe with gpt-5.4-mini, run before choosing luna as the second cloud provider.
    # Not a cell (1 run, 1 query, no n): kept out of the T2 table and the totals. Declared, not deleted.
    "p1cloud_mistral_gpt54mini": "probe: 1 run with gpt-5.4-mini, before choosing luna as the 2nd cloud provider — not a cell",
}


STORE_FILTER = {"tpcds_mysql": "noplan"}


def count_runs(d, store):
    n = t = 0
    fl = STORE_FILTER.get(store)
    for f in glob.glob(d + "*.json"):
        try:
            j = json.load(open(f))
        except Exception:
            continue
        if fl and fl not in str(j.get("model")):
            continue
        w = j.get("writer"); w = w.get("model") if isinstance(w, dict) else w
        if j.get("outcome") == "timeout" and not w:
            t += 1
        else:
            n += 1
    return n, t


def main():
    docs = {}
    for dp in glob.glob("documentation/experiments/final/p1/*.md"):
        txt = open(dp, encoding="utf-8", errors="ignore").read()
        for m in re.findall(r"Cell `([a-z0-9_\-]+)`", txt):
            docs[m] = dp.split("/")[-1]

    groups = collections.OrderedDict([
        ("IN THE PAPER — cell documented", []),
        ("INFEASIBILITY MEASUREMENT — cited, no cell", []),
        ("EARLIER ERA / P2 — outside the P1 regime", []),
        ("FRAGMENT / PROBE — not a cell", []),
        ("UNCLASSIFIED — review before publishing", []),
    ])
    tot = collections.Counter()
    for d in sorted(glob.glob(".cache/suggestions_*/")):
        s = d.split("suggestions_")[1][:-1]
        n, t = count_runs(d, s)
        if n + t == 0:
            continue
        if s in docs:
            g, note = "IN THE PAPER — cell documented", f"[`{docs[s]}`](experiments/final/p1/{docs[s]})"
        elif s in INFEASIBILITY:
            g, note = "INFEASIBILITY MEASUREMENT — cited, no cell", INFEASIBILITY[s]
        elif s in EARLIER_ERA:
            g, note = "EARLIER ERA / P2 — outside the P1 regime", EARLIER_ERA[s]
        elif s in FRAGMENTS:
            g, note = "FRAGMENT / PROBE — not a cell", FRAGMENTS[s]
        elif re.match(r"^(system_|final_|imdb_|masking_|flash_ab|cache_|op2c|iia_|heldout|"
                      r"crossengine|guided_|scaffv4|tpcds_mysql_aided|aided|alllocal|"
                      r"qwen_aided_hint|6_fresh|iv_job|q11_verify|probe_)", s):
            g = "EARLIER ERA / P2 — outside the P1 regime"
            note = ("earlier era — regime different from P1 (writer `pro`/`chat`, or `+hint`, or "
                    "`masking`, or plan on). Not counted in any paper number")
        else:
            g, note = "UNCLASSIFIED — review before publishing", "**classify by hand**"
        groups[g].append((s, n, t, note))
        tot[g] += n

    print("# ARTIFACT MANIFEST — P1\n")
    print("> **Generated by `scripts/gen_artifact_manifest.py`.** One line per execution store,")
    print("> stating **what it is** and **whether it's in the paper**. Regenerate after any campaign.")
    print(">")
    print("> **Why it exists.** The artifact contains more data than the paper describes — 28 cells")
    print("> go into the results, and the rest is earlier era, probe, or infeasibility measurement.")
    print("> **Nothing was deleted** (project rule: move and declare, never delete). This file states")
    print("> exactly what each thing is, so the difference is a **declared criterion** and not an")
    print("> open question.\n")
    for g, rows in groups.items():
        if not rows:
            continue
        print(f"\n## {g}  — {len(rows)} stores · {tot[g]} runs\n")
        print("| store | runs | +timeouts | what it is |")
        print("|---|---|---|---|")
        for s, n, t, note in sorted(rows, key=lambda x: -x[1]):
            print(f"| `{s}` | {n} | {t} | {note} |")
    print(f"\n\n## Totals\n")
    for g in groups:
        if groups[g]:
            print(f"- {g}: **{tot[g]} runs** across {len(groups[g])} stores")
    print(f"\n**Only the first group counts toward the paper's numbers** (**{tot['IN THE PAPER — cell documented']} runs**).")


if __name__ == "__main__":
    main()
