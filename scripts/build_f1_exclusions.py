#!/usr/bin/env python3
"""Builds the canonical exclusion/reclassification manifest of frame F1 (EDBT 2027 revision, #266).

SINGLE SOURCE: `.cache/reval_487_full_gate/final_metrics_snapshot.json` -> `evidencias.exclusoes`
(produced by revalidating the 487 accepted runs with the `full_multiset_digest` gate in `src/`,
2026-12-22). This script only COPIES the lists from there and attaches each run's metadata, read from
the revalidation manifest (`.cache/reval_487_full_gate/manifest.json`) and from the Q' verdicts
(`results_qprime.jsonl`). It decides nothing: the snapshot decides what is excluded.

Lists (key -> effect in frame F1):
  S2_q25_sf1            EXCLUDE — 39 q25 lands adjudicated on the truncated SF1: 35 empty-vs-empty
                        MATCHes (vacuous) + 1 Q' timeout + 3 MISMATCHes (L8: Q' returns 3 rows, Q 0).
  AL_q25                EXCLUDE — 1 pre-logging land (AL/llama q25): vacuous on intact SF1 as well.
  C4_q5                 REFERENCE ONLY (frame F2) — on intact SF1 the original Q does not finish within
                        the 120 s cap, so it cannot be adjudicated. Not applied in F1.
  pre_logging_para_sf1  RECLASSIFY — 6 runs without the `perf_scale` tag whose runtimes are in the SF1
                        range: they no longer count as full scale (they become SF1-dependent).

OVERLAP: AL_q25 is ALSO in pre_logging_para_sf1. Precedence: EXCLUSION wins (an excluded run is not
a land, so it has no scale). `f1_frame.py` applies this; the assert below documents the expected
overlap (exactly 1 run).

Auxiliary list (December controls, outside the 487 base):
  controles_q25_sf1     EXCLUDE in `rev_r2_d3_compare.py` / `rev_r2_d3b_compare.py` — q25 lands of the
                        A/B arms of the uninformed-writer control. Same reason as S2_q25_sf1 (q25's Q
                        returns 0 rows on SF1, on the intact instance too); mechanical rule:
                        `outcome=rewrite_correct` and query q25 and SF1-dependent.

Note: the manifest's keys and `motivo` (reason) strings are kept in Portuguese, byte-identical to the
harness copy, so that `--check` compares the published JSON exactly. See the glossary in
`documentation/experiments/revision_edbt27/README.md`.

Usage:
    python3 scripts/build_f1_exclusions.py            # writes the manifest (refuses to overwrite if different)
    python3 scripts/build_f1_exclusions.py --check    # only checks that the manifest on disk matches the snapshot
"""
from __future__ import annotations

import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
SNAP = ".cache/reval_487_full_gate/final_metrics_snapshot.json"
REVAL_MAN = ".cache/reval_487_full_gate/manifest.json"
REVAL_QP = ".cache/reval_487_full_gate/results_qprime.jsonl"
OUT = "documentation/experiments/revision_edbt27/f1_exclusions.json"

CONTROL_STORES = ["suggestions_rev_r2_uninformed_flash", "suggestions_rev_r2_paired_c1_flash",
                  "suggestions_rev_r2b_uninformed_flash", "suggestions_rev_r2b_paired_p1_1b_flash",
                  "suggestions_rev_r2b_paired_p1_1b_redo_flash"]
CONTROL_PAIRINGS = ["documentation/experiments/revision_edbt27/arm_b_pairing_c1.json",
                    "documentation/experiments/revision_edbt27/arm_b_pairing_p1_1b.json"]


def sf1_dependent(r: dict) -> bool:
    e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
    return (bool(e.get("original_floor_ms")) or bool(r.get("float_sensitive_sf1_only"))
            or e.get("perf_scale") == "SF1")


def controls_q25() -> list[dict]:
    qname = {}
    for p in CONTROL_PAIRINGS:
        for x in json.load(open(p))["pairs"]:
            qname[x["query_hash"]] = x["query"]
    out = []
    for store in CONTROL_STORES:
        for f in sorted(glob.glob(f".cache/{store}/*.json")):
            r = json.load(open(f))
            if (r.get("outcome") == "rewrite_correct" and qname.get(r.get("query_hash")) == "q25"):
                assert sf1_dependent(r), f"full-scale q25 control land — revisit the rule: {f}"
                # data strings kept verbatim (Portuguese) so the manifest matches byte-for-byte
                out.append({"run_file": f, "store": store.replace("suggestions_", ""), "query_id": "q25",
                            "scale": "SF1-dep", "motivo": "q25: Q devolve 0 linhas no SF1 (vácuo)"})
    return out


def build() -> dict:
    snap = json.load(open(SNAP))
    ex = snap["evidencias"]["exclusoes"]
    man = {x["run_file"]: x for x in json.load(open(REVAL_MAN))["runs"]}
    qp = {}
    for line in open(REVAL_QP):
        r = json.loads(line)
        qp[r["key"]] = r
    # reason strings, by revalidation category (data, kept verbatim):
    #   vacuous: Q and Q' return 0 rows on SF1 / non-equivalent: Q' multiset != Q on SF1 /
    #   Q' without a verdict (timeout) on SF1
    reason = {"MATCH_VACUOUS_EMPTY": "vácuo: Q e Q' devolvem 0 linhas no SF1",
              "MISMATCH": "não-equivalente: multiset de Q' ≠ Q no SF1",
              "TIMEOUT": "Q' sem veredicto (timeout) no SF1", "MATCH": "MATCH"}

    def meta(f: str, extra: str | None = None) -> dict:
        x = man[f]
        cat = qp[x["qp_key"]]["category"] if x["qp_key"] in qp else None
        d = {"run_file": f, "store": x["store"], "cell": x["cell"], "query_id": x["query_id"],
             "engine": x["engine"], "instance": x["instance"], "reval_category": cat,
             "motivo": extra or reason.get(cat, cat)}
        return d

    lists = {
        "S2_q25_sf1": [meta(f) for f in ex["S2_q25_sf1"]],
        # pre-logging; on SF1 (original and intact) Q returns 0 rows: vacuous
        "AL_q25": [meta(f, "pré-logging; no SF1 (original e íntegro) Q devolve 0 linhas: vácuo") for f in ex["AL_q25"]],
        # intact SF1: Q does not finish within 120 s => no adjudication (frame F2 only)
        "C4_q5": [meta(f, "SF1 íntegro: Q não termina em 120 s ⇒ sem adjudicação (só quadro F2)") for f in ex["C4_q5"]],
        # no perf_scale tag; runtime in the SF1 range => SF1-dependent
        "pre_logging_para_sf1": [meta(f, "sem tag perf_scale; tempo na faixa do SF1 ⇒ SF1-dependente")
                                 for f in ex["pre_logging_para_sf1"]],
    }
    s2 = set(ex["S2_q25_sf1"]); al = set(ex["AL_q25"]); pl = set(ex["pre_logging_para_sf1"])
    c4 = set(ex["C4_q5"])
    cats = [x["reval_category"] for x in lists["S2_q25_sf1"]]
    assert len(s2) == 39 and cats.count("MATCH_VACUOUS_EMPTY") == 35 and cats.count("MISMATCH") == 3 \
        and cats.count("TIMEOUT") == 1, ("unexpected S2", len(s2), cats)
    assert len(al) == 1 and len(c4) == 1 and len(pl) == 6
    assert al <= pl and not (al & s2) and not (s2 & pl) and not (c4 & (s2 | al | pl)), "unexpected overlap"
    # rule descriptions below are data (Portuguese, verbatim); in English:
    #   efeito_excluir: the run stays in the run denominator (2,014) but stops being a land
    #                   (effective outcome = 'excluded'); T1 and mech_f do not change
    #   efeito_reclassificar: the land no longer counts as full scale (SF1-dependent)
    #   precedencia: exclusion > reclassification (AL_q25 is in pre_logging_para_sf1)
    #   controles: controles_q25_sf1 applies only to the uninformed-writer control stores
    return {
        "schema": "f1_exclusions/v1",
        "fonte": SNAP,
        "snapshot_generated_at": snap["generated_at"],
        "regras": {
            "F1": {"excluir": ["S2_q25_sf1", "AL_q25"], "reclassificar_sf1": ["pre_logging_para_sf1"]},
            "F2": {"excluir": ["S2_q25_sf1", "AL_q25", "C4_q5"], "reclassificar_sf1": ["pre_logging_para_sf1"]},
            "efeito_excluir": "o run continua no denominador de runs (2.014) mas deixa de ser land "
                              "(outcome efetivo = 'excluded'); T1 e mech_f não mudam",
            "efeito_reclassificar": "o land deixa de contar como escala cheia (SF1-dependente)",
            "precedencia": "exclusão > reclassificação (AL_q25 ∈ pre_logging_para_sf1)",
            "controles": "controles_q25_sf1 aplica-se só aos stores do controlo de escritor não informado",
        },
        "sobreposicoes": {"AL_q25 ∩ pre_logging_para_sf1": sorted(al & pl)},
        "contagens": {k: len(v) for k, v in lists.items()},
        **lists,
        "controles_q25_sf1": controls_q25(),
    }


def main() -> None:
    m = build()
    m["contagens"]["controles_q25_sf1"] = len(m["controles_q25_sf1"])
    if os.path.exists(OUT):
        cur = json.load(open(OUT))
        if cur == m:
            print(f"OK: {OUT} already matches the snapshot ({m['contagens']})")
            return
        if "--check" in sys.argv:
            sys.exit(f"ERROR: {OUT} DIVERGES from the snapshot")
        sys.exit(f"ERROR: {OUT} exists and diverges — not overwriting; delete it by hand if intentional")
    if "--check" in sys.argv:
        sys.exit(f"ERROR: {OUT} does not exist")
    json.dump(m, open(OUT, "w"), indent=1, ensure_ascii=False)
    print(f"wrote {OUT}: {m['contagens']} · overlap {m['sobreposicoes']}")


if __name__ == "__main__":
    main()
