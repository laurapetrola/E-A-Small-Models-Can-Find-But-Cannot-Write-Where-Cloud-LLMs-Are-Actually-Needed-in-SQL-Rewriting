#!/usr/bin/env python3
"""R1-D3 / R2-D7 — DISTRIBUIÇÃO DE SPEEDUP, REGRESSÕES, REDUÇÃO AGREGADA E AMORTIZAÇÃO.

⭐ O QUE OS REVISORES PEDIRAM, e que a contagem de lands não responde: um land diz *quantas*
   queries aceleraram; não diz *quanto*, nem quantas PIORARAM, nem se o conselho se paga.
   Este script lê os stores (⛔ não toca no banco) e produz as quatro coisas:
     1. distribuição de speedup — mediana, média, média GEOMÉTRICA, percentis;
     2. regressões — % de execuções que pioraram e a MAGNITUDE da pior (tail risk);
     3. redução agregada do workload — baseline somado vs. melhor reescrita aceita, por célula;
     4. break-even de amortização — quantas execuções repetidas pagam a inferência.

⛔⛔ A ARMADILHA NÚMERO UM: NÃO MISTURAR LIMITE INFERIOR COM MEDIDA. Quando a original estoura o
   orçamento, o store grava `original_floor_ms` + `improvement_lower_bound_pct` — um "≥ X%", não um
   "X%". Juntá-los na mesma estatística já produziu um "89%" que não existia (era mistura de
   `≥X%` com medidas). Aqui os dois conjuntos são contados e reportados SEPARADAMENTE, sempre.
   ⚠️ E os de limite inferior são as queries PESADAS — onde o ganho real é MAIOR. ⇒ Reportar a
   mediana só sobre os medidos é CONSERVADOR, e isso tem de ser dito no paper.

⛔⛔ A ARMADILHA NÚMERO DOIS: O LABELER NÃO É PARTE DO ADVISOR. `metrics.total_inference_ms` soma
   FIND + WRITE + **labeler**, e o labeler é instrumento de MEDIÇÃO nosso (rotula a técnica
   descoberta), não um custo que um utilizador pagaria. Incluí-lo INFLA o break-even. Por isso o
   break-even sai em DUAS versões, e a do produto é a que exclui o labeler.

⚠️ REGRESSÃO VIVE FORA DOS LANDS. Uma reescrita que passa o S=1 mas fica MAIS LENTA é `no_gain`,
   não `rewrite_correct`. ⇒ A varredura de regressões cobre TODOS os outcomes com os dois tempos
   medidos; ⛔ olhar só os lands daria 0% de regressão por construção.

Uso:
    .venv/bin/python scripts/speedup_distribution_table.py
    .venv/bin/python scripts/speedup_distribution_table.py --latex   # corpo da tabela p/ o apêndice
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import statistics as st
from collections import defaultdict

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rotulos() -> dict[str, tuple]:
    """O mapa canónico das 28 células, lido de gen_table_T1.py — ⛔ não duplicar aqui.
    Uma segunda cópia divergiria em silêncio, e o número publicado sairia de uma delas."""
    src = open(os.path.join(RAIZ, "scripts", "gen_table_T1.py")).read()
    blk = src[src.index("ROTULO = {"):src.index("FILTRO =")]
    out = {}
    for m in re.finditer(
        r'"([^"]+)":\s*\(\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)"\s*\)',
        blk,
    ):
        out[m.group(1)] = m.groups()[1:]
    return out


def carregar() -> list[dict]:
    recs = []
    for store, (cod, arm, ds, eng, acha, escreve) in rotulos().items():
        d = os.path.join(RAIZ, ".cache", "suggestions_" + store)
        if not os.path.isdir(d):
            d = os.path.join(RAIZ, ".cache", store)
        for f in glob.glob(os.path.join(d, "*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            # FILTRO do T1: `tpcds_mysql` é store MISTO (regime plan + noplan); só o noplan é P1.
            if store == "tpcds_mysql" and "noplan" not in (r.get("model") or ""):
                continue
            r["_cod"], r["_arm"], r["_ds"], r["_eng"] = cod, arm, ds, eng
            recs.append(r)
    return recs


def et(r: dict) -> dict:
    return ((r.get("metrics") or {}).get("execution_time") or {}) or {}


def geo(xs: list[float]) -> float | None:
    xs = [x for x in xs if x and x > 0]
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else None


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] if lo == hi else xs[lo] * (hi - k) + xs[hi] * (k - lo)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--latex", action="store_true", help="imprime o corpo LaTeX da tabela do apêndice")
    ap.add_argument("--out", default=".cache/_r1d3_speedup_distribution.json")
    a = ap.parse_args()

    recs = carregar()
    lands = [r for r in recs if r.get("outcome") == "rewrite_correct"]

    # ── 1. DISTRIBUIÇÃO DE SPEEDUP ────────────────────────────────────────────────────────────
    # ⛔ `medidos` exige original_ms E optimized_ms. `limite` são os que só têm o "≥".
    medidos = [r for r in lands if et(r).get("original_ms") and et(r).get("optimized_ms")]
    limite = [r for r in lands if not et(r).get("original_ms") and et(r).get("improvement_lower_bound_pct")]
    melhoria = [et(r)["improvement_pct"] for r in medidos if et(r).get("improvement_pct") is not None]
    speedup = [et(r)["original_ms"] / et(r)["optimized_ms"] for r in medidos if et(r)["optimized_ms"]]
    lb = [et(r)["improvement_lower_bound_pct"] for r in limite]

    print("=" * 78)
    print("1. DISTRIBUIÇÃO DE SPEEDUP  (apenas lands com ganho MEDIDO)")
    print("=" * 78)
    print(f"  runs no corpus      : {len(recs)}")
    print(f"  lands (S=1 + ganho) : {len(lands)}")
    print(f"  ├─ ganho MEDIDO     : {len(medidos)}")
    print(f"  └─ só LIMITE INF.   : {len(limite)}   ⛔ NÃO entram nas estatísticas abaixo")
    if melhoria:
        print(f"\n  melhoria %  mediana {st.median(melhoria):6.1f}   média {st.fmean(melhoria):6.1f}")
        print(f"              p25 {pct(melhoria,.25):5.1f} · p50 {pct(melhoria,.50):5.1f} · "
              f"p75 {pct(melhoria,.75):5.1f} · p90 {pct(melhoria,.90):5.1f}")
        print(f"              intervalo {min(melhoria):.1f} a {max(melhoria):.1f}")
    if speedup:
        print(f"\n  ⭐ speedup   média GEOMÉTRICA {geo(speedup):.2f}x   mediana {st.median(speedup):.2f}x")
        print(f"              máx {max(speedup):.1f}x · mín {min(speedup):.2f}x")
        # ⛔⛔ O MÁXIMO É LIXO QUANDO O BASELINE É SUB-SEGUNDO. Um rácio de 155.500x vem de uma
        #    original de ~0,2 ms: é divisão por quase-zero, não uma otimização de cinco ordens de
        #    grandeza. ⇒ ⛔ NUNCA citar o máximo bruto no paper. A média geométrica sobre o
        #    subconjunto >1s é o número defensável, e é esse que se reporta.
        sub = [et(r)["original_ms"] / et(r)["optimized_ms"] for r in medidos
               if et(r)["optimized_ms"] and et(r)["original_ms"] > 1000]
        if sub:
            print(f"  ⭐ só baseline >1s (n={len(sub)}): geométrica {geo(sub):.2f}x · "
                  f"mediana {st.median(sub):.2f}x · máx {max(sub):.1f}x")
            print("     ⛔ é ESTE o speedup a citar — o máximo global vem de baseline sub-ms")
    if lb:
        print(f"\n  ⚠️ os {len(lb)} de limite inferior: mediana ≥{st.median(lb):.1f}% "
              f"(são as queries PESADAS ⇒ o conjunto medido é CONSERVADOR)")

    # ── 2. REGRESSÕES ─────────────────────────────────────────────────────────────────────────
    # ⚠️ Sobre TODOS os outcomes com os dois tempos: uma reescrita mais lenta é `no_gain`.
    comparaveis = [r for r in recs if et(r).get("original_ms") and et(r).get("optimized_ms")]
    piores = [(et(r)["improvement_pct"], r) for r in comparaveis
              if et(r).get("improvement_pct") is not None and et(r)["improvement_pct"] < 0]
    print("\n" + "=" * 78)
    print("2. REGRESSÕES  (reescrita mais LENTA que a original) — tail risk")
    print("=" * 78)
    print(f"  execuções com os dois tempos medidos : {len(comparaveis)}")
    print(f"  das quais REGREDIRAM                 : {len(piores)}"
          f"  ({100*len(piores)/len(comparaveis):.1f}%)" if comparaveis else "")
    if piores:
        # ⛔⛔ PERCENTAGEM SOBRE BASELINE SUB-SEGUNDO É RUÍDO, NÃO TAIL RISK. Uma original de
        #    0,2 ms que vira 200 ms é "−100.000%" e não significa nada operacionalmente: são
        #    200 ms. Reportar só a percentagem produz um número que o revisor destrói em uma
        #    linha. ⇒ Partir pelas MESMAS bandas do limiar de ganho (executor.py:109) e dar o
        #    tail risk também em MILISSEGUNDOS ABSOLUTOS, que é o que dói na prática.
        def banda(ms: float) -> str:
            return "<=1s" if ms <= 1000 else ("1-10s" if ms <= 10000 else ">10s")

        for b in ("<=1s", "1-10s", ">10s"):
            sub = [(p, r) for p, r in piores if banda(et(r)["original_ms"]) == b]
            comp = [r for r in comparaveis if banda(et(r)["original_ms"]) == b]
            if not comp:
                continue
            mags = sorted(p for p, _ in sub)
            abs_ms = sorted(et(r)["optimized_ms"] - et(r)["original_ms"] for _, r in sub)
            print(f"  baseline {b:6s} n={len(comp):4d}  regrediram {len(sub):3d} "
                  f"({100*len(sub)/len(comp):5.1f}%)", end="")
            if mags:
                print(f"  mediana {st.median(mags):7.1f}%  pior +{abs_ms[-1]:.0f}ms")
            else:
                print()
        abs_all = sorted(((et(r)["optimized_ms"] - et(r)["original_ms"]), p, r) for p, r in piores)
        print("  ⭐ as 5 piores em TEMPO ABSOLUTO (o que um utilizador sentiria):")
        for d_ms, p, r in abs_all[-5:][::-1]:
            e = et(r)
            print(f"    +{d_ms:9.0f}ms ({p:9.1f}%)  {r['_cod']:8s} {r.get('outcome',''):16s} "
                  f"{e['original_ms']:9.0f} -> {e['optimized_ms']:9.0f}ms")
        aceitas = [p for p, r in piores if r.get("outcome") == "rewrite_correct"]
        print(f"  ⭐ regressões ACEITAS como land: {len(aceitas)}" +
              ("   ⇒ o limiar de ganho está a funcionar" if not aceitas else "   ⛔ INVESTIGAR"))

    # ── 3. REDUÇÃO AGREGADA DO WORKLOAD, por célula ───────────────────────────────────────────
    # ⭐ Por (célula, query): mediana do baseline vs MELHOR reescrita aceita. Mediana, não soma de
    #    runs: n varia por célula, e somar runs daria peso a quem correu mais vezes.
    print("\n" + "=" * 78)
    print("3. REDUÇÃO AGREGADA DO WORKLOAD  (só queries com land de ganho medido)")
    print("=" * 78)
    porcel = defaultdict(lambda: defaultdict(lambda: {"base": [], "opt": []}))
    for r in medidos:
        s = porcel[r["_cod"]][r.get("query_hash")]
        s["base"].append(et(r)["original_ms"])
        s["opt"].append(et(r)["optimized_ms"])
    print(f"  {'célula':9s} {'queries':>7s} {'baseline(s)':>12s} {'melhor(s)':>11s} {'redução':>9s}")
    agreg = {}
    for cod in sorted(porcel):
        qs = porcel[cod]
        b = sum(st.median(v["base"]) for v in qs.values()) / 1000
        o = sum(min(v["opt"]) for v in qs.values()) / 1000
        red = 100 * (b - o) / b if b else 0
        agreg[cod] = {"queries": len(qs), "baseline_s": round(b, 2), "melhor_s": round(o, 2),
                      "reducao_pct": round(red, 1)}
        print(f"  {cod:9s} {len(qs):7d} {b:12.2f} {o:11.2f} {red:8.1f}%")
    print("  ⚠️ `melhor` = a reescrita aceita MAIS RÁPIDA por query ⇒ é um TETO por célula,")
    print("     não o que uma única execução entrega. Declarar como tal.")

    # ── 4. BREAK-EVEN DE AMORTIZAÇÃO ──────────────────────────────────────────────────────────
    # ceil(T_inferência / (T_baseline - T_reescrita)) = execuções repetidas para pagar o conselho.
    print("\n" + "=" * 78)
    print("4. BREAK-EVEN DE AMORTIZAÇÃO  (execuções repetidas para pagar a inferência)")
    print("=" * 78)
    be_prod, be_tot = [], []
    for r in medidos:
        e, m = et(r), (r.get("metrics") or {})
        poupa = e["original_ms"] - e["optimized_ms"]
        if poupa <= 0:
            continue
        tot = m.get("total_inference_ms") or r.get("inference_ms")
        # ⛔ O labeler é instrumento NOSSO, não custo do utilizador ⇒ fora do número do produto.
        prod = (tot - (m.get("labeler_inference_ms") or 0)) if tot else None
        if prod:
            be_prod.append(math.ceil(prod / poupa))
        if tot:
            be_tot.append(math.ceil(tot / poupa))
    for rot, xs in (("PRODUTO (FIND+WRITE, sem labeler)", be_prod),
                    ("com o labeler incluído", be_tot)):
        if xs:
            print(f"  {rot:36s} n={len(xs):3d}  mediana {st.median(xs):6.0f}x  "
                  f"p25 {pct(xs,.25):5.0f}x · p75 {pct(xs,.75):6.0f}x  "
                  f"mín {min(xs)}x · máx {max(xs)}x")
    # ⚠️⚠️ MEDIDO 21/11: o labeler NÃO move a mediana (134x nos dois) — move só a cauda (p25 18 vs
    #    21, máx 574k vs 724k). ⛔ Não escrever que "o labeler infla o break-even": os dados não
    #    sustentam isso na tendência central. Excluí-lo continua correto por DEFINIÇÃO (é
    #    instrumento nosso), não por tamanho do efeito. Reportar o efeito medido, não o presumido.
    if be_prod and be_tot:
        d = st.median(be_tot) - st.median(be_prod)
        print(f"  ⚠️ efeito do labeler na mediana: {d:+.0f} execuções ⇒ "
              + ("desprezável; excluí-lo é questão de DEFINIÇÃO, não de magnitude"
                 if abs(d) < 5 else "material, usar a linha PRODUTO"))
    # ⛔⛔ O BREAK-EVEN SÓ SIGNIFICA ALGO EM BASELINE >1s. Com baseline sub-segundo a poupança é de
    #    milissegundos, e dividir ~90 s de inferência por 0,5 ms dá 574.457 execuções — número que
    #    descreve a aritmética, não a engenharia. ⇒ É a linha abaixo que vai para o paper.
    be_pesado = []
    for r in medidos:
        e, m = et(r), (r.get("metrics") or {})
        poupa = e["original_ms"] - e["optimized_ms"]
        tot = m.get("total_inference_ms") or r.get("inference_ms")
        if poupa > 0 and tot and e["original_ms"] > 1000:
            be_pesado.append(math.ceil((tot - (m.get("labeler_inference_ms") or 0)) / poupa))
    if be_pesado:
        print(f"\n  ⭐ SÓ baseline >1s (n={len(be_pesado)}): mediana {st.median(be_pesado):.0f}x · "
              f"p25 {pct(be_pesado,.25):.0f}x · p75 {pct(be_pesado,.75):.0f}x · máx {max(be_pesado)}x")
        print(f"     {100*sum(1 for x in be_pesado if x<=10)/len(be_pesado):.0f}% pagam-se em "
              f"≤10 execuções · {100*sum(1 for x in be_pesado if x<=100)/len(be_pesado):.0f}% em ≤100")
        print("     ⛔ é ESTA a linha a citar; a global é contaminada por baseline sub-segundo")

    saida = {
        "runs_corpus": len(recs), "lands": len(lands),
        "ganho_medido": len(medidos), "so_limite_inferior": len(limite),
        "melhoria_pct": {"mediana": round(st.median(melhoria), 2) if melhoria else None,
                         "media": round(st.fmean(melhoria), 2) if melhoria else None,
                         "p25": pct(melhoria, .25), "p75": pct(melhoria, .75), "p90": pct(melhoria, .90)},
        "speedup": {"geometrico": round(geo(speedup), 3) if speedup else None,
                    "mediana": round(st.median(speedup), 3) if speedup else None,
                    "max": round(max(speedup), 2) if speedup else None},
        "regressoes": {"comparaveis": len(comparaveis), "n": len(piores),
                       "pct": round(100 * len(piores) / len(comparaveis), 2) if comparaveis else None,
                       "pior_pct": round(min(p for p, _ in piores), 2) if piores else None},
        "reducao_agregada_por_celula": agreg,
        "break_even": {"produto_mediana": st.median(be_prod) if be_prod else None,
                       "com_labeler_mediana": st.median(be_tot) if be_tot else None},
    }
    json.dump(saida, open(os.path.join(RAIZ, a.out), "w"), indent=1, ensure_ascii=False)
    print(f"\n  → {a.out}")

    if a.latex:
        print("\n" + "=" * 78)
        print("CORPO LaTeX (apêndice) — ⛔ conferir contra a saída acima antes de colar")
        print("=" * 78)
        print(r"\textbf{Cell} & \textbf{Queries} & \textbf{Baseline (s)} & "
              r"\textbf{Best accepted (s)} & \textbf{Reduction} \\")
        print(r"\midrule")
        for cod, v in sorted(agreg.items()):
            print(f"{cod} & {v['queries']} & {v['baseline_s']:.2f} & {v['melhor_s']:.2f} & "
                  f"{v['reducao_pct']:.1f}\\% \\\\")


if __name__ == "__main__":
    main()
