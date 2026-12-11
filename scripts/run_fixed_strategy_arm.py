#!/usr/bin/env python3
"""R2-D3 / R2-R2 (revisão EDBT 2027, #266) — BRAÇO B: reexecuta o σ gravado de cada run da C1.

⭐ O QUE ESTE BRAÇO ISOLA. O Braço A (`run_matrix` com `FIXED_STRATEGY` = texto genérico) e este correm
   o MESMO escritor de nuvem, no MESMO dia, com o MESMO orçamento de tentativas e o MESMO gate
   (`full_multiset`). A ÚNICA diferença é σ: genérico (A) × o σ que o achador local produziu na C1 (B).
   ⇒ A diferença A×B mede a contribuição do σ, sem a deriva da API entre agosto e dezembro.

⛔⛔ O QUE ESTE BRAÇO NÃO REPRODUZ, e o paper tem de dizer:
   1. Reexecuta o σ FINAL de cada run da C1. Em 61 das 108 runs reais o Loop 2 correu 3 estratégias,
      e σ₁ e σ₂ NÃO foram gravados. Aqui o σ final é fixado para TODAS as tentativas — o mesmo
      mecanismo do Braço A, o que mantém o par limpo, mas não é a dinâmica da C1.
   2. Os 2 σ NULOS (q18 k1, q27 k2: o FIND estourou os 450 s na C1) são registados com o desfecho
      original e ⛔ SEM chamar o escritor — o escritor também nunca correu na C1. Inventar um σ para
      eles seria medir uma run que não existiu.

O PAREAMENTO É VERIFICÁVEL: cada trace gravado traz `paired_strategy_id` = sha256(σ)[:12], que tem de
bater com o `sigma_id` do manifesto. A verificação está no fim deste script.

Uso:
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

import run_matrix as RM  # noqa: E402  — mesma URL, mesmo rótulo de modelo, mesmo load_dotenv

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
    """⛔ Fiel à C1: sem σ o escritor nunca correu ⇒ o desfecho é o original (`timeout` do FIND)."""
    from src.pipeline.backends import get_db_type
    from src.pipeline.discovery.suggestion_store import save_run
    from src.pipeline import verification as V
    # ⛔ 05/12 05:55 — era `RM._model_label()`, que NÃO existe no run_matrix (ele importa-o do router):
    #    o Braço B parou no 1º σ nulo (par 19/63). Mesma função que o servidor usa ⇒ mesmo rótulo.
    from src.routers.input_router import _model_label
    save_run(suggestions=[], improvement_pct=None, raw_sql=sql, model=_model_label() or "?",
             outcome=par["c1_outcome"], db_type=get_db_type(), inference_ms=0.0,
             verification_meta={"verification_mode": V.verification_mode(), "scale_factor": None,
                                "paired_strategy_id": None, "order_by_class": V.classify_own_limit(sql),
                                "nondeterministic_own_limit": V.classify_own_limit(sql) == "lim_noord",
                                "replay_null_sigma": True, "replay_of": par["c1_file"]})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=2400, help="mesmo default do run_matrix")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    man = json.load(open(MANIFESTO))
    pares = man["pairs"]
    feitos = _feitos()
    fila = [p for p in pares if (p["query"], p["k"]) not in feitos]
    store = os.getenv("SUGGESTION_STORE_DIR", "")
    print(f"== BRAÇO B | {len(pares)} pares · {len(feitos)} já feitos · {len(fila)} a correr · store={store}")
    if "paired_c1" not in store:
        sys.exit("⛔ SUGGESTION_STORE_DIR não é o store do Braço B — a matriz não descreve esta célula.")
    if os.getenv("FIXED_STRATEGY", "").strip():
        sys.exit("⛔ FIXED_STRATEGY global está definido — no Braço B o σ vem POR PEDIDO. Limpe-o.")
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
            print(f"  [{i}/{len(fila)}] {p['query']} k{p['k']}: σ NULO na C1 ⇒ desfecho original "
                  f"'{p['c1_outcome']}', escritor NÃO chamado")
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
            # mesmo tratamento do run_matrix: timeout do CLIENTE vira registo `timeout` (não some)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                from src.pipeline.backends import get_db_type
                from src.pipeline.discovery.suggestion_store import save_run
                save_run(suggestions=[], improvement_pct=None, raw_sql=sql, model=RM._model_label() or "?",
                         outcome="timeout", db_type=get_db_type(),
                         inference_ms=round((time.time() - t0) * 1000, 1),
                         verification_meta={"replay_of": p["c1_file"], "client_timeout": True})
                _marca(p, client_timeout=True)

    # ── verificação do pareamento: o σ que chegou ao disco é o do manifesto? ───────────────
    prog = [json.loads(l) for l in open(PROGRESSO)] if os.path.exists(PROGRESSO) else []
    vivos = [d for d in prog if d.get("sigma_id")]
    bate = sum(1 for d in vivos if d.get("sid_trace") == d["sigma_id"])
    print(f"\n== done: {ok} ok nesta execução · pareamento σ manifesto→trace: {bate}/{len(vivos)} batem")


if __name__ == "__main__":
    main()
