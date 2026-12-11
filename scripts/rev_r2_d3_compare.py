#!/usr/bin/env python3
"""R2-D3 / R2-R2 (revisão EDBT 2027, #266) — consolidação: Braço A (σ genérico) × Braço B (σ real da C1)
× C1 original (agosto, referência de deriva).

⭐ CRITÉRIOS FIXADOS ANTES DE VER OS RESULTADOS (escrito enquanto o lote corria, 04/12):
  - run REAL = qualquer registo ⛔ EXCETO timeout de socket do cliente (`outcome=timeout` sem writer
    e sem σ). É a regra da v1; esses registos são contados à parte, nunca no denominador.
  - n = 3 por query em TODOS os braços. A C1 tem n=5 ⇒ trunca-se às 3 PRIMEIRAS runs reais por ordem
    cronológica — as MESMAS 63 que alimentaram o Braço B (manifesto `arm_b_pairing_c1.json`).
  - cobertura (k/21)   = queries com ≥1 `rewrite_correct` nas suas 3 runs.
  - aceitação (m/63)   = runs com `rewrite_correct`.
  - mech_f             = runs com `mechanics_failed`.
  - S=1 (equivalência) = runs que PASSARAM o gate: `rewrite_correct` + `no_gain`
                         (`no_gain` = S=1 sem ganho acima do limiar proporcional).
  - speedup            = mediana + IQR só sobre ganho MEDIDO; ⛔ limites inferiores (`original_floor_ms`)
                         contados à parte, NUNCA misturados (lição do "89%" que não existia).
  - pareamento         = no Braço B, o `paired_strategy_id` do trace tem de bater com o `sigma_id` do
                         manifesto. Lido do DISCO (a resposta HTTP já descartou campos uma vez).
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
from collections import Counter, defaultdict

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(RAIZ)

MAN = json.load(open("documentation/experiments/revision_edbt27/arm_b_pairing_c1.json"))
QNAME = {p["query_hash"]: p["query"] for p in MAN["pairs"]}
C1_FILES = {p["c1_file"] for p in MAN["pairs"]}


def is_socket_timeout(r: dict) -> bool:
    return r.get("outcome") == "timeout" and not r.get("writer") and not r.get("replay_null_sigma")


def load(store: str, only_files: set[str] | None = None, n: int = 3):
    per = defaultdict(list); sock = 0
    for f in sorted(glob.glob(f".cache/{store}/*.json")):
        if only_files is not None and os.path.basename(f) not in only_files:
            continue
        r = json.load(open(f))
        if is_socket_timeout(r):
            sock += 1; continue
        per[r.get("query_hash")].append(r)
    return {h: v[:n] for h, v in per.items()}, sock


def pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def resumo(nome: str, per: dict, sock: int) -> dict:
    runs = [r for v in per.values() for r in v]
    oc = Counter(r.get("outcome") for r in runs)
    landq = {QNAME.get(h, h[:8]) for h, v in per.items() if any(r.get("outcome") == "rewrite_correct" for r in v)}
    med, lb = [], []
    for r in runs:
        if r.get("outcome") != "rewrite_correct":
            continue
        e = (r.get("metrics") or {}).get("execution_time") or {}
        if e.get("improvement_pct") is not None:
            med.append(e["improvement_pct"])
        elif e.get("improvement_lower_bound_pct") is not None:
            lb.append(e["improvement_lower_bound_pct"])
    m = (r.get("metrics") or {} for r in runs)
    tin = tout = calls = 0
    for x in m:
        tin += x.get("writer_tokens_in") or 0; tout += x.get("writer_tokens_out") or 0
        calls += x.get("writer_calls") or 0
    return {"braço": nome, "queries": len(per), "runs": len(runs), "socket_timeouts": sock,
            "cobertura": len(landq), "aceitação": oc["rewrite_correct"],
            "mech_f": oc["mechanics_failed"], "s1": oc["rewrite_correct"] + oc["no_gain"],
            "sem_d": oc["equivalence_failed_semantic"] + oc["equivalence_failed_structural"],
            "outros": {k: v for k, v in oc.items() if k not in ("rewrite_correct", "no_gain",
                       "mechanics_failed", "equivalence_failed_semantic", "equivalence_failed_structural")},
            "med": round(st.median(med), 1) if med else None,
            "iqr": (round(pct(med, .25), 1), round(pct(med, .75), 1)) if len(med) >= 2 else None,
            "n_med": len(med), "n_lb": len(lb), "lb_med": round(st.median(lb), 1) if lb else None,
            "land_queries": landq, "tok_in": tin, "tok_out": tout, "calls": calls}


def main() -> None:
    A_per, A_sock = load("suggestions_rev_r2_uninformed_flash")
    B_per, B_sock = load("suggestions_rev_r2_paired_c1_flash")
    C_per, C_sock = load("suggestions_p1cloud_qwen_flash", only_files=C1_FILES)
    R = [resumo("A · σ genérico (dez)", A_per, A_sock),
         resumo("B · σ da C1, reexecutado (dez)", B_per, B_sock),
         resumo("C1 original (ago) · mesmas 63", C_per, C_sock)]

    print("| braço | runs | cobertura | aceitação | S=1 | sem_d | mech_f | speedup mediana [IQR] (n medido · n LB) | socket TO |")
    print("|---|---|---|---|---|---|---|---|---|")
    for x in R:
        iqr = f"[{x['iqr'][0]}–{x['iqr'][1]}]" if x["iqr"] else "—"
        print(f"| {x['braço']} | {x['runs']} | **{x['cobertura']}/21** | {x['aceitação']}/{x['runs']} | "
              f"{x['s1']}/{x['runs']} | {x['sem_d']} | {x['mech_f']} | {x['med']}% {iqr} "
              f"({x['n_med']} · {x['n_lb']}) | {x['socket_timeouts']} |")
    for x in R:
        if x["outros"]:
            print(f"  outros desfechos em {x['braço']}: {x['outros']}")

    A, B, C = (set(x["land_queries"]) for x in R)
    srt = lambda s: sorted(s, key=lambda q: int(q[1:]) if q[1:].isdigit() else 999)
    print("\n── interseção por query (cobertura) ──")
    print(f"  A ∩ B (ambos)        : {len(A & B):2d}  {srt(A & B)}")
    print(f"  só B (σ real ajuda)  : {len(B - A):2d}  {srt(B - A)}")
    print(f"  só A (genérico basta): {len(A - B):2d}  {srt(A - B)}")
    print(f"  nenhum               : {21 - len(A | B):2d}  {srt(set(MAN_Q) - (A | B))}")
    print(f"\n── deriva da API: B (dez) × C1 (ago), MESMO σ ──  só B: {srt(B - C)} · só C1: {srt(C - B)}")

    # pareamento verificado no DISCO
    bate = tot = 0; falhas = []
    for h, v in B_per.items():
        pares_q = [p for p in MAN["pairs"] if p["query_hash"] == h]
        for p, r in zip(pares_q, v):
            if p["sigma_null"]:
                continue
            tot += 1
            if r.get("paired_strategy_id") == p["sigma_id"]:
                bate += 1
            else:
                falhas.append((p["query"], p["k"], p["sigma_id"], r.get("paired_strategy_id")))
    print(f"\n── pareamento σ manifesto→trace (DISCO): {bate}/{tot} batem" + (f" · ⛔ {falhas[:4]}" if falhas else ""))

    # ── ESTRATIFICAÇÃO pela vantagem do σ_final — 3 ESTRATOS (emenda 04/12 19:08, ANTES dos resultados) ──
    # A versão anterior comparava 23 × 38, e os 38 misturavam 6 aceites com 32 não-aceites da C1: não
    # isolava a vantagem. A vantagem só existe onde o σ_final SOBREVIVEU ao feedback E foi aceite (G2).
    #   G1 = aceite na tentativa 1 (σ_final = σ₁, sem vantagem) · G2 = aceite na 2–3 (única vantagem
    #   possível) · G3 = não-aceite na C1 (o 3.º σ falhado) · nulos à parte.
    def estrato(p):
        if p["sigma_null"]:
            return "nulo"
        if p["c1_outcome"] == "rewrite_correct":
            return "G1 aceite@1" if p["c1_strategy_attempts"] == 1 else "G2 aceite@2-3"
        return "G3 não-aceite"
    estr = {k: [0, 0] for k in ("G1 aceite@1", "G2 aceite@2-3", "G3 não-aceite", "nulo")}
    for h, v in B_per.items():
        for p, r in zip([p for p in MAN["pairs"] if p["query_hash"] == h], v):
            e = estr[estrato(p)]
            e[1] += 1
            e[0] += r.get("outcome") == "rewrite_correct"
    print("── Braço B por estrato (a vantagem do σ_final só é possível em G2):")
    for k, (a, n) in estr.items():
        print(f"   {k:15s} aceitação {a}/{n}" + (f" = {100*a/n:.0f}%" if n else ""))
    tot_land = sum(a for a, _ in estr.values()); tot = sum(n for _, n in estr.values())
    g2_land = estr["G2 aceite@2-3"][0]
    if tot:
        print(f"   ⭐ impacto MÁXIMO da vantagem: aceitação global {tot_land}/{tot} = {100*tot_land/tot:.0f}% · "
              f"pior caso (os {g2_land} lands de G2 contados como não-aceites) "
              f"{tot_land-g2_land}/{tot} = {100*(tot_land-g2_land)/tot:.0f}%")

    vm = Counter(r.get("verification_mode") for per in (A_per, B_per) for v in per.values() for r in v)
    sf = Counter(r.get("scale_factor") for per in (A_per, B_per) for v in per.values() for r in v)
    print(f"── metadados: verification_mode={dict(vm)} · scale_factor={dict(sf)}")
    for x in R[:2]:
        print(f"── tokens {x['braço']}: in {x['tok_in']:,} · out {x['tok_out']:,} · chamadas {x['calls']}")


MAN_Q = {p["query"] for p in MAN["pairs"]}

if __name__ == "__main__":
    main()
