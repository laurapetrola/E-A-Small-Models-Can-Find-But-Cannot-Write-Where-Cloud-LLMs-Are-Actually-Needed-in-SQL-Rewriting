"""Consolidação do Passo 3B (SQLStorm TPC-DS, 40 queries × n=3 × 2 braços). Só lê stores e manifesto.

⛔ Sem banco, sem LLM, sem servidor.

Regras (pré-definidas em `step3_sqlstorm_generalization.md` §4):
  - marcador de timeout do CLIENTE (outcome=timeout, writer=None, errors vazio) ⇒ SAI; vale o registo real
    do servidor (ss_20186 run1, ss_21190 run2) ou a repetição (ss_25074 run1).
  - `timeout` restante = o ÚLTIMO passe do FIND estourou ARCHITECT_TIMEOUT_S=450 (input_router._classify_outcome).
  - cobertura = queries com ≥1 `rewrite_correct` / 40; aceitação = `rewrite_correct` / runs.
  - ganho = mediana [IQR] de `metrics.execution_time.improvement_pct` (medido); limite inferior à parte.
  - SF20 pleno = mesmo critério da T7 (sem `original_floor_ms`, sem `float_sensitive_sf1_only`).
  - >100 linhas = `linhas` medido pelo filtro em SF20 (manifesto `selecao.queries`).
"""
import collections, glob, json, statistics as st

MAN = "documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json"
FIX_TS = "2026-12-06T08:00"     # correção do contador do FIND (_strategy_counters)
FIND_TIMEOUT_MS = 450_000


def norm(s):
    return " ".join((s or "").split())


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
    sel = json.load(open(MAN))["selecao"]["queries"]
    meta = {}
    for q in sel:
        sid = "ss_" + q["query"].replace(".sql", "")
        sql = json.load(open(f"queries/sqlstorm/TPCDS/{sid}.json"))["sql"]
        meta[norm(sql)] = (sid, q["linhas"], q["mais_de_100_linhas"])
    big = {v[0] for v in meta.values() if v[2]}
    print(f"queries: {len(meta)} · com >100 linhas em SF20: {len(big)}\n")

    # registos sem raw_sql (marcadores do cliente) mapeiam-se pelo query_hash dos outros registos
    h2s = {}
    for f in glob.glob(".cache/suggestions_rev_r1_sqlstorm_*/*.json"):
        r = json.load(open(f))
        if norm(r.get("raw_sql")) in meta:
            h2s[r["query_hash"]] = meta[norm(r["raw_sql"])][0]
    res = {}
    for arm in ("aided", "raw"):
        per = collections.defaultdict(list); markers = []
        for f in sorted(glob.glob(f".cache/suggestions_rev_r1_sqlstorm_{arm}/*.json")):
            r = json.load(open(f))
            sid = h2s[r["query_hash"]]
            if r["outcome"] == "timeout" and not r.get("writer") and not r.get("errors"):
                markers.append((sid, r["timestamp"][:19])); continue
            per[sid].append(r)
        runs = [r for v in per.values() for r in v]
        oc = collections.Counter(r["outcome"] for r in runs)
        cov = {s for s, v in per.items() if any(r["outcome"] == "rewrite_correct" for r in v)}
        g, lb, g20 = [], [], []; land20 = 0; cov20 = set()
        for s, v in per.items():
            for r in v:
                if r["outcome"] != "rewrite_correct":
                    continue
                e = (r.get("metrics") or {}).get("execution_time") or {}
                sf20 = not e.get("original_floor_ms") and not r.get("float_sensitive_sf1_only")
                if e.get("improvement_pct") is not None:
                    g.append(e["improvement_pct"])
                    if sf20:
                        g20.append(e["improvement_pct"])
                elif e.get("improvement_lower_bound_pct") is not None:
                    lb.append(e["improvement_lower_bound_pct"])
                if sf20:
                    land20 += 1; cov20.add(s)
        # >100 linhas
        rb = [r for s, v in per.items() if s in big for r in v]
        ocb = collections.Counter(r["outcome"] for r in rb)
        covb = {s for s in cov if s in big}
        # verificação dos passes pré-correção (só Aided): FIND total > attempts × 450 s ⇒ passe extra certo
        extra = []
        for s, v in per.items():
            for r in v:
                if r["timestamp"] >= FIX_TS:
                    continue
                m = r.get("metrics") or {}
                find_ms = (m.get("total_inference_ms") or 0) - (m.get("writer_inference_ms") or 0) \
                    - (m.get("labeler_inference_ms") or 0) - (m.get("index_advisor_inference_ms") or 0)
                if find_ms > (r.get("strategy_attempts") or 1) * FIND_TIMEOUT_MS:
                    extra.append((s, r["outcome"], r.get("strategy_attempts"), round(find_ms / 1000)))
        pre = sum(1 for r in runs if r["timestamp"] < FIX_TS)
        res[arm] = dict(runs=len(runs), q=len(per), cov=len(cov), cov20=len(cov20), land=oc["rewrite_correct"],
                        land20=land20, oc=oc, g=g, lb=lb, g20=g20, markers=markers, nb=len(rb), ocb=ocb,
                        covb=len(covb), extra=extra, pre=pre,
                        n_per_q=collections.Counter(len(v) for v in per.values()))

    print("| | Aided-Cloud | Raw |\n|---|---|---|")
    A, R = res["aided"], res["raw"]
    row = lambda k, f: print(f"| {k} | {f(A)} | {f(R)} |")
    row("runs (após tirar marcadores do cliente)", lambda x: f"{x['runs']} ({x['q']} queries; runs/query {dict(x['n_per_q'])})")
    row("marcadores do cliente retirados", lambda x: ", ".join(f"{s} {t}" for s, t in x["markers"]) or "—")
    row("**cobertura k/40**", lambda x: f"**{x['cov']}/40**")
    row("cobertura só SF20 pleno", lambda x: f"{x['cov20']}/40")
    row("**aceitação m/120**", lambda x: f"**{x['land']}/{x['runs']}**")
    row("aceitação só SF20 pleno", lambda x: f"{x['land20']}/{x['runs']}")
    for o in ("rewrite_correct", "no_gain", "equivalence_failed_semantic", "equivalence_failed_structural",
              "mechanics_failed", "timeout", "unverified"):
        row(f"`{o}`", lambda x, o=o: x["oc"].get(o, 0))
    row("**ganho medido, mediana [IQR]**", lambda x: f"**{fmt(x['g'])}**")
    row("ganho medido, só SF20 pleno", lambda x: fmt(x["g20"]))
    row("lands só com limite inferior", lambda x: f"{len(x['lb'])}" + (f" (mediana {st.median(x['lb']):.1f}%)" if x["lb"] else ""))
    row("queries >100 linhas: cobertura", lambda x: f"{x['covb']}/{len(big)}")
    row("queries >100 linhas: runs", lambda x: x["nb"])
    row("queries >100 linhas: `equivalence_failed_semantic`", lambda x: x["ocb"].get("equivalence_failed_semantic", 0))
    row("queries >100 linhas: `rewrite_correct`", lambda x: x["ocb"].get("rewrite_correct", 0))
    row("queries ≤100 linhas: `equivalence_failed_semantic`",
        lambda x: x["oc"].get("equivalence_failed_semantic", 0) - x["ocb"].get("equivalence_failed_semantic", 0))
    row("runs pré-correção do FIND", lambda x: x["pre"])
    row("pré-correção com passe extra do FIND comprovado", lambda x: x["extra"] or "0")


if __name__ == "__main__":
    main()
