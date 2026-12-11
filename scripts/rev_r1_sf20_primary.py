"""R1/R2-D2 — números PRIMÁRIOS do P1 restritos aos lands adjudicados em SF20 PLENO.

Só lê os stores (`.cache/suggestions_*`). ⛔ Sem banco, sem LLM, sem servidor.

Critério de "SF20 pleno" = o MESMO da T7 (`gen_table_T1.py::t7`): land `rewrite_correct` SEM
`original_floor_ms` E SEM `float_sensitive_sf1_only`. Os demais dependeram da instância SF1 (união).

Por célula:
  - cobertura total   = queries com ≥1 land (qualquer escala)  / queries da célula
  - cobertura SF20    = queries com ≥1 land em SF20 pleno      / queries da célula
  - aceitação         = lands / runs (total e SF20)
  - ganho total       = mediana [IQR] de `improvement_pct` top-level sobre TODOS os lands — é o número
                        que o P1 reportava (⚠️ nos lands com floor é o limite inferior, não ganho medido)
  - ganho SF20        = mediana [IQR] de `metrics.execution_time.improvement_pct` só nos lands SF20 pleno

Denominadores como na T1/T7: timeouts de baseline sem writer NÃO são runs; sem truncar a n=3 (é a
mesma base dos 487 lands da T7).
"""
import collections, glob, json, statistics as st, sys

sys.path.insert(0, "scripts")
from gen_table_T1 import ROTULO, FILTRO  # noqa: E402


def pct(v, q):
    v = sorted(v); k = (len(v) - 1) * q; f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)


def fmt(v):
    if not v:
        return "—"
    if len(v) == 1:
        return f"{v[0]:.1f}% (n=1)"
    return f"{st.median(v):.1f}% [{pct(v, .25):.1f}–{pct(v, .75):.1f}] (n={len(v)})"


def main():
    print("| célula | braço | dataset | banco | ACHA | ESCREVE | queries | runs | cobertura total | "
          "**cobertura SF20** | lands total | **lands SF20** | ganho total (todos os lands) | "
          "**ganho SF20 pleno** |")
    print("|" + "---|" * 14)
    T = collections.Counter(); gall, g20 = [], []
    for store, (cod, arm, ds, eng, acha, escreve) in ROTULO.items():
        q_all, q20, qs = set(), set(), set(); runs = l_all = l20 = 0; ga, gs = [], []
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
                continue
            h = r.get("query_hash"); qs.add(h); runs += 1
            if r.get("outcome") != "rewrite_correct":
                continue
            e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
            l_all += 1; q_all.add(h)
            if r.get("improvement_pct") is not None:
                ga.append(r["improvement_pct"])
            if not e.get("original_floor_ms") and not r.get("float_sensitive_sf1_only"):
                l20 += 1; q20.add(h)
                if e.get("improvement_pct") is not None:
                    gs.append(e["improvement_pct"])
        if not qs:
            continue
        T["q"] += len(qs); T["runs"] += runs; T["la"] += l_all; T["l20"] += l20
        T["ca"] += len(q_all); T["c20"] += len(q20); gall += ga; g20 += gs
        print(f"| `{cod}` | {arm} | {ds} | {eng} | {acha} | {escreve} | {len(qs)} | {runs} | "
              f"{len(q_all)}/{len(qs)} | **{len(q20)}/{len(qs)}** | {l_all} | **{l20}** | {fmt(ga)} | "
              f"**{fmt(gs)}** |")
    print(f"| **TOTAL** | | | | | | {T['q']} | {T['runs']} | {T['ca']}/{T['q']} | "
          f"**{T['c20']}/{T['q']}** | {T['la']} | **{T['l20']}** | {fmt(gall)} | **{fmt(g20)}** |")


if __name__ == "__main__":
    main()
