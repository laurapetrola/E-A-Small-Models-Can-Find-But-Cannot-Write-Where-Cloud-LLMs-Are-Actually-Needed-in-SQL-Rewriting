#!/usr/bin/env python3
"""R2-D3 / R2-R2 (EDBT 2027 revision, #266) — ARM B: re-runs the recorded σ of each C1 run.

WHAT THIS ARM ISOLATES. Arm A (`run_matrix` with `FIXED_STRATEGY` = generic text) and this one run
   the SAME cloud writer, on the SAME day, with the SAME attempt budget and the SAME gate
   (`full_multiset`). The ONLY difference is σ: generic (A) × the σ that the local finder produced in C1 (B).
   ⇒ The A×B difference measures the contribution of σ, without the API drift between August and December.

WHAT THIS ARM DOES NOT REPRODUCE, and the paper has to say so:
   1. It re-runs the FINAL σ of each C1 run. In 61 of the 108 real runs Loop 2 ran 3 strategies,
      and σ₁ and σ₂ were NOT recorded. Here the final σ is fixed for ALL attempts — the same
      mechanism as Arm A, which keeps the pair clean, but it is not the C1 dynamics.
   2. The 2 NULL σ (q18 k1, q27 k2: the FIND blew past the 450 s in C1) are recorded with the original
      outcome and WITHOUT calling the writer — the writer never ran in C1 either. Inventing a σ for
      them would mean measuring a run that never existed.

THE PAIRING IS VERIFIABLE: each recorded trace carries `paired_strategy_id` = sha256(σ)[:12], which must
match the manifest's `sigma_id`. The check is at the end of this script.

Usage:
    .venv/bin/python scripts/run_fixed_strategy_arm.py --dry-run
    .venv/bin/python scripts/run_fixed_strategy_arm.py
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
import urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "scripts"))
os.chdir(RAIZ)

import run_matrix as RM  # noqa: E402  — same URL, same model label, same load_dotenv

MANIFESTO = "documentation/experiments/revision_edbt27/arm_b_pairing_c1.json"
PROGRESSO = "documentation/experiments/revision_edbt27/arm_b_progress.jsonl"


def _sql_da_query(stem: str) -> str:
    for d in ("curated", "heldout", "non-curated"):
        p = f"queries/{d}/TPCDS/{stem}.json"
        if os.path.exists(p):
            return json.load(open(p))["sql"]
    raise FileNotFoundError(stem)


def _feitos() -> set[tuple[str, int]]:
    if not os.path.exists(PROGRESSO):
        return set()
    return {(d["query"], d["k"]) for d in map(json.loads, open(PROGRESSO)) if d.get("done")}


def _marca(par: dict, **extra) -> None:
    with open(PROGRESSO, "a") as f:
        f.write(json.dumps({"query": par["query"], "k": par["k"], "done": True,
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra}) + "\n")


def _registar_sigma_nulo(par: dict, sql: str) -> None:
    """Faithful to C1: without σ the writer never ran ⇒ the outcome is the original one (the FIND's `timeout`)."""
    from src.pipeline.backends import get_db_type
    from src.pipeline.discovery.suggestion_store import save_run
    from src.pipeline import verification as V
    # 05/12 05:55 — it was `RM._model_label()`, which does NOT exist in run_matrix (it imports it from the router):
    #    Arm B stopped at the 1st null σ (pair 19/63). Same function the server uses ⇒ same label.
    from src.routers.input_router import _model_label
    save_run(suggestions=[], improvement_pct=None, raw_sql=sql, model=_model_label() or "?",
             outcome=par["c1_outcome"], db_type=get_db_type(), inference_ms=0.0,
             verification_meta={"verification_mode": V.verification_mode(), "scale_factor": None,
                                "paired_strategy_id": None, "order_by_class": V.classify_own_limit(sql),
                                "nondeterministic_own_limit": V.classify_own_limit(sql) == "lim_noord",
                                "replay_null_sigma": True, "replay_of": par["c1_file"]})


def main() -> None:
    global PROGRESSO
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=2400, help="same default as run_matrix")
    ap.add_argument("--dry-run", action="store_true")
    # 11/12 (Step 2b, P1-1b): the same runner for any source cell. Defaults = Step 2 (C1), byte-identical.
    ap.add_argument("--manifest", default=MANIFESTO)
    ap.add_argument("--progress", default=PROGRESSO)
    ap.add_argument("--store-tag", default="paired_c1", help="substring the Arm B store must contain")
    a = ap.parse_args()
    PROGRESSO = a.progress

    man = json.load(open(a.manifest))
    pares = man["pairs"]
    feitos = _feitos()
    fila = [p for p in pares if (p["query"], p["k"]) not in feitos]
    store = os.getenv("SUGGESTION_STORE_DIR", "")
    print(f"== ARM B | {len(pares)} pairs · {len(feitos)} already done · {len(fila)} to run · store={store}")
    if a.store_tag not in store:
        sys.exit("SUGGESTION_STORE_DIR is not the Arm B store — the matrix does not describe this cell.")
    if os.getenv("FIXED_STRATEGY", "").strip():
        sys.exit("global FIXED_STRATEGY is set — in Arm B σ comes PER REQUEST. Clear it.")
    if a.dry_run:
        for p in fila[:5]:
            print(f"   {p['query']} k{p['k']}  σ={'NULO' if p['sigma_null'] else p['sigma_id']}")
        return

    ok = 0
    for i, p in enumerate(fila, 1):
        sql = _sql_da_query(p["query"])
        t0 = time.time()
        if p["sigma_null"]:
            _registar_sigma_nulo(p, sql)
            _marca(p, sigma_null=True)
            print(f"  [{i}/{len(fila)}] {p['query']} k{p['k']}: NULL σ in C1 ⇒ original outcome "
                  f"'{p['c1_outcome']}', writer NOT called")
            continue
        try:
            data = json.dumps({"sql": sql, "fixed_strategy": p["sigma"]}).encode()
            req = urllib.request.Request(RM.URL, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=a.timeout) as r:
                res = json.loads(r.read())
            em = (res.get("metrics") or {}).get("execution_time", {})
            g = em.get("improvement_pct") if em.get("improvement_pct") is not None else em.get("improvement_lower_bound_pct")
            print(f"  [{i}/{len(fila)}] {p['query']} k{p['k']}: approved={res.get('approved')} "
                  f"gain={g} σ={p['sigma_id']} sid_trace={res.get('paired_strategy_id')} ({time.time()-t0:.0f}s)")
            _marca(p, sigma_id=p["sigma_id"], sid_trace=res.get("paired_strategy_id"))
            ok += 1
        except Exception as e:
            msg = str(e)[:200]
            print(f"  [{i}/{len(fila)}] {p['query']} k{p['k']}: FAILED → {msg} ({time.time()-t0:.0f}s)")
            # same handling as run_matrix: a CLIENT timeout becomes a `timeout` record (it does not disappear)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                from src.pipeline.backends import get_db_type
                from src.pipeline.discovery.suggestion_store import save_run
                from src.routers.input_router import _model_label  # RM._model_label does not exist (05/12 bug)
                save_run(suggestions=[], improvement_pct=None, raw_sql=sql, model=_model_label() or "?",
                         outcome="timeout", db_type=get_db_type(),
                         inference_ms=round((time.time() - t0) * 1000, 1),
                         verification_meta={"replay_of": p["c1_file"], "client_timeout": True})
                _marca(p, client_timeout=True)

    # ── pairing check: is the σ that reached the disk the manifest's? ───────────────
    prog = [json.loads(l) for l in open(PROGRESSO)] if os.path.exists(PROGRESSO) else []
    vivos = [d for d in prog if d.get("sigma_id")]
    bate = sum(1 for d in vivos if d.get("sid_trace") == d["sigma_id"])
    print(f"\n== done: {ok} ok in this execution · σ pairing manifest→trace: {bate}/{len(vivos)} match")


if __name__ == "__main__":
    main()
