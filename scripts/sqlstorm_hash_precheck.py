#!/usr/bin/env python3
"""Passo 3B (revisão EDBT 2027, #266) — DIAGNÓSTICO, ⛔ não é critério de seleção.

Mede, para cada query da `selecao` do manifesto SQLStorm, o hash `full_multiset` do ORIGINAL exatamente
como o executor o faz (mesmo `backend.sample_hash`, mesmo orçamento `SAMPLE_HASH_TIMEOUT_S`, primária SF20).
Se o hash do original não fecha no orçamento, TODAS as runs dessa query acabam `unverified` (foi o que
aconteceu à q1 no Passo 2, via fallback SF1). Saber isto ANTES de gastar ~40 h de máquina.

Só leitura. ⛔ Recusa correr com uma cadeia de medição viva.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(RAIZ)
sys.path.insert(0, RAIZ)
MANIFEST = "documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json"


def main() -> None:
    vivos = subprocess.run(["bash", "-c", "ps -eo args --no-headers | grep -E "
                            "'[r]ev_r2_d3[.]sh|[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|"
                            "[r]ev_r1_sqlstorm[.]sh|[s]qlstorm_prepare[.]py'"],
                           capture_output=True, text=True).stdout.strip()
    if vivos:
        sys.exit(f"⛔ há medição a correr:\n{vivos}")
    from dotenv import load_dotenv
    load_dotenv(".env")
    from src.pipeline.backends import get_backend
    budget = int(os.getenv("SAMPLE_HASH_TIMEOUT_S", "120"))
    b = get_backend()
    man = json.load(open(MANIFEST))
    sel = man["selecao"]["queries"]
    out, falhas = [], 0
    print(f"== HASH PRECHECK · {len(sel)} queries · full_multiset · orçamento {budget}s · SF20")
    for q in sel:
        sql = open(f"external/sqlstorm/v1.0/tpcds/queries/{q['query']}").read().strip().rstrip(";").strip()
        t = time.perf_counter()
        h, err = b.sample_hash(sql, timeout_s=budget, full_result_check=True)
        dt = time.perf_counter() - t
        ok = h is not None
        falhas += not ok
        out.append({"query": q["query"], "linhas": q["linhas"], "latencia_s": q["latencia_s"],
                    "hash_s": round(dt, 2), "hash_ok": ok, "erro": (str(err).splitlines()[0][:160] if err else None)})
        print(f"  {'✅' if ok else '⛔'} {q['query']:>10}  {q['linhas']:>8} linhas  query {q['latencia_s']:6.2f}s  "
              f"hash {dt:6.2f}s" + ("" if ok else f"  {out[-1]['erro']}"))
    man["selecao"]["hash_precheck"] = {"orcamento_s": budget, "medido_em": time.strftime("%Y-%m-%d %H:%M:%S"),
                                       "falhas": falhas, "queries": out}
    json.dump(man, open(MANIFEST, "w"), indent=1, ensure_ascii=False)
    print(f"== {len(sel) - falhas}/{len(sel)} fecham o hash no orçamento · {falhas} ficariam `unverified`")


if __name__ == "__main__":
    main()
