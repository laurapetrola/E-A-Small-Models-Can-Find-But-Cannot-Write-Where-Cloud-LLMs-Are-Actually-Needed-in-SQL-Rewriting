#!/usr/bin/env python3
"""R2-D1 — EQUIVALÊNCIA NO RESULT-SET COMPLETO, sem o `LIMIT 100` do gate.

⭐ O QUE ISTO RESPONDE. O revisor #2 pergunta: *e se o result-set divergir DEPOIS da linha 100?*
   O gate de produção tem duas camadas (digest das 100 primeiras + cardinalidade total do
   `EXPLAIN ANALYZE`), logo divergência de VOLUME já é apanhada. Resta UM furo: mesma cardinalidade,
   valores diferentes depois da centésima. Este script mede exatamente esse furo.

⛔⛔ O TRABALHO É PEQUENO, E ISSO É UM ACHADO — NÃO UM ATALHO. Das 19 queries com land nas cinco
   células auditadas, 16 trazem `LIMIT 100` + `ORDER BY` na PRÓPRIA query (especificação TPC-DS) ⇒ o
   result-set tem no máximo 100 linhas ⇒ NÃO EXISTE linha 101 e a amostra do gate já era o conjunto
   completo. Só 2 queries não têm `LIMIT` próprio, e uma delas devolve 1 linha por construção.
   ⇒ O teste substantivo são ~20 reescritas distintas, das quais 4 são a única query ilimitada.
   Por isso o default de `--scope` é `nolimit`. ⛔ Não trocar para `all` sem motivo: re-executar 156
   pares em SF20 para confirmar o que a forma da query já garante é gasto sem informação.
   Detalhe e as frases para o paper em
   documentation/article/experimentation_article/corrections/correction.md

⚠️ DIVERGÊNCIA DE DIGEST NÃO É PROVA DE NÃO-EQUIVALÊNCIA. `(t.*)::text` renderiza tipos: `numeric`
   e `double precision` com o mesmo valor saem como `1.50` e `1.5`. Por isso cada divergência guarda
   uma AMOSTRA das linhas para adjudicação MANUAL. ⛔ Nunca reportar o número bruto de divergências
   como "reescritas não-equivalentes" sem olhar a amostra.

⚠️ ORDEM TOTAL COM `COLLATE "C"`. O grupo A corre em SF20 e o B em SF1 — instâncias DIFERENTES. Sem
   `COLLATE "C"` a collation default pode divergir entre elas e produzir divergência FALSA.

Uso:
    .venv/bin/python scripts/verify_full_resultset.py --dry-run
    .venv/bin/python scripts/verify_full_resultset.py --group A --yes
    .venv/bin/python scripts/verify_full_resultset.py --group B --yes     # exige VERIFY_DB_URI != DB_URI
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# As CINCO células da auditoria de aderência (= os 161 lands citados na §4.4 do paper).
# ⛔ Não é o corpus: o corpus tem 487 lands em 28 células. Se alargar, declarar no paper.
CELULAS = {
    "p1cloud_llama_flash": "P1-1a",
    "p1cloud_mistral_flash": "P1-1b",
    "p1cloud_deepseek_flash": "P1-1c",
    "p1cloud_qwen_flash": "C1",
    "p1_qwen_aided_local_schemalink": "SL1",
}

# ⭐ O digest tem de ser calculado DENTRO do banco: em SF20 o conjunto completo são milhões de
#    linhas, e trazê-las para Python mede a rede, não o banco.
SQL_DIGEST = """
SELECT count(*) AS n,
       md5(coalesce(string_agg(linha, E'\\n' ORDER BY linha COLLATE "C"), '')) AS digest
FROM (SELECT (t.*)::text AS linha FROM ({inner}) t) s
"""

SQL_AMOSTRA = """
SELECT linha FROM (SELECT (t.*)::text AS linha FROM ({inner}) t) s
ORDER BY linha COLLATE "C" OFFSET {off} LIMIT {lim}
"""


def norm(sql: str | None) -> str:
    return " ".join((sql or "").split()).lower()


def h(sql: str | None) -> str:
    return hashlib.md5(norm(sql).encode()).hexdigest()


def classe_limite(sql: str | None) -> str:
    """Como a query ORIGINAL se comporta quanto a `LIMIT` — decide se o teste tem sentido.

    `lim_ord`    → `LIMIT n` com `ORDER BY` antes: result-set <= n linhas, determinístico.
                   ⛔ Nada existe depois da linha 100: o teste é VACUOSO.
    `lim_noord`  → `LIMIT n` sem `ORDER BY`: a própria query é não-determinística (quais n linhas
                   é escolha do plano) ⇒ equivalência a nível de SQL mal-definida. ⚠️ Declarar.
    `nolimit`    → sem `LIMIT` próprio ⇒ o único caso em que pode haver linha 101. ⭐ O teste real.
    """
    s = norm(sql).rstrip(";").strip()
    m = re.search(r"\blimit\s+(\d+)\s*$", s)
    if not m:
        return "nolimit"
    return "lim_ord" if re.search(r"\border\s+by\b", s[: m.start()][-400:]) else "lim_noord"


def carregar() -> list[dict]:
    """Os lands das cinco células, deduplicados por (query, SQL reescrito normalizado).

    ⚠️ Deduplicar importa: há 5 pares cujo SQL reescrito é idêntico a outro ⇒ 161 runs são 156
    reescritas distintas. Re-executar os 161 repetiria trabalho sem informação nova."""
    vistos: dict[tuple, dict] = {}
    for store, cod in CELULAS.items():
        for f in sorted(glob.glob(f".cache/suggestions_{store}/*.json")):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            if r.get("outcome") != "rewrite_correct":
                continue
            orig, novo = r.get("raw_sql"), r.get("optimized_sql")
            if not orig or not novo:
                continue
            k = (r.get("query_hash"), h(novo))
            if k in vistos:
                vistos[k]["runs"] += 1
                continue
            et = (r.get("metrics") or {}).get("execution_time") or {}
            vistos[k] = {
                "par_id": f"{r.get('query_hash', '?')[:12]}_{h(novo)[:8]}",
                "celula": cod,
                "store": store,
                "query_hash": r.get("query_hash"),
                "classe": classe_limite(orig),
                # ⭐ Sem baseline em escala cheia (a original estourou) ⇒ grupo B ⇒ adjudicar em SF1,
                #    onde a original COMPLETA. É o caminho que executor.py:512 já usa.
                "grupo": "B" if et.get("original_floor_ms") else "A",
                "float_sensitive": bool(r.get("float_sensitive_sf1_only")),
                "raw_sql": orig,
                "optimized_sql": novo,
                "runs": 1,
            }
    return list(vistos.values())


def preflight(uri: str, grupo: str, verify_uri: str | None) -> None:
    """⛔⛔ A GUARDA DE MATRIZ. Correr a célula errada é o modo de falha mais caro deste projeto:
    o resultado SAI, parece válido, e está medido contra o banco errado. Aqui recusamos cedo."""
    from sqlalchemy import create_engine, text

    if grupo == "B":
        if not verify_uri:
            sys.exit("⛔ grupo B exige VERIFY_DB_URI no .env (a instância SF1).")
        if verify_uri.strip() == (os.getenv("DB_URI") or "").strip():
            sys.exit(
                "⛔ VERIFY_DB_URI == DB_URI. O 'fallback SF1' apontaria para a MESMA instância,\n"
                "   e o grupo B (original em timeout) não teria onde completar. Corrija o .env."
            )
    try:
        eng = create_engine(uri, pool_pre_ping=True)
        conn_ctx = eng.connect()
    except Exception as e:
        # ⚠️ Banco em pé é pré-requisito, não detalhe: os contêineres TPC-DS vivem FORA deste repo
        # (`find -iname "*docker*"` aqui = vazio). Mensagem curta em vez de traceback.
        alvo = re.sub(r"(://[^:]*:)[^@]*@", r"\1***@", uri)
        sys.exit(f"⛔ não consegui ligar a {alvo}\n   {str(e).splitlines()[0][:160]}\n"
                 "   Suba o contêiner TPC-DS SF20 e confira DB_URI no .env.")
    with conn_ctx as c:
        db = c.execute(text("select current_database()")).scalar()
        # TPC-DS tem `store_sales`; o IMDb/JOB não. As 5 células são 100% TPC-DS ⇒ se não houver
        # `store_sales`, o .env está apontado para outro workload.
        tpcds = c.execute(text("select to_regclass('store_sales') is not null")).scalar()
        print(f"  banco={db}  store_sales={'sim' if tpcds else 'NAO'}")
        if not tpcds:
            sys.exit(
                "⛔ `store_sales` não existe neste banco ⇒ não é TPC-DS.\n"
                "   As 5 células auditadas são 100% TPC-DS/PostgreSQL. Verifique DB_URI/DB_TYPE."
            )
        # ⚠️ Sem ANALYZE fresco o planner fica flat, a original trava e o resultado é lixo —
        # falha SILENCIOSA que já custou um dia neste projeto. Avisar, não adivinhar.
        vazio = c.execute(
            text(
                "select count(*) from pg_stats s join pg_class r on r.relname=s.tablename "
                "where s.tablename='store_sales'"
            )
        ).scalar()
        if not vazio:
            print("  ⚠️ `store_sales` SEM estatísticas ⇒ corra scripts/analyze_dbs.py ANTES.")


def digest(eng, sql: str, budget_s: int) -> tuple[int | None, str | None, str | None]:
    """⛔⛔ CONEXÃO PRÓPRIA POR LADO, não uma partilhada. Se a ORIGINAL estoura o
    `statement_timeout`, o PostgreSQL aborta a transação e TODO comando seguinte devolve
    `InFailedSqlTransaction` — a reescrita herdava o erro da original e ficava impossível saber se
    ELA teria completado. Mordeu no par 1aaf0913/P1-1c (21/11): original em timeout ⇒ reescrita
    reportada como erro sem nunca ter sido executada."""
    from sqlalchemy import text

    inner = (sql or "").strip().rstrip(";").strip()
    try:
        with eng.connect() as conn:
            conn.execute(text(f"SET statement_timeout = '{int(budget_s)}s'"))
            row = conn.execute(text(SQL_DIGEST.format(inner=inner))).fetchone()
            return int(row[0]), row[1], None
    except Exception as e:
        return None, None, str(e).splitlines()[0][:300]


def amostra(eng, sql: str, off: int, lim: int, budget_s: int) -> list[str]:
    """⛔ Também com conexão própria, pelo mesmo motivo do `digest`."""
    from sqlalchemy import text

    inner = (sql or "").strip().rstrip(";").strip()
    try:
        with eng.connect() as conn:
            conn.execute(text(f"SET statement_timeout = '{int(budget_s)}s'"))
            return [r[0] for r in conn.execute(text(SQL_AMOSTRA.format(inner=inner, off=off, lim=lim)))]
    except Exception:
        return []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", choices=["A", "B"], default="A",
                    help="A = baseline SF20 medido (corre em DB_URI) · B = original em timeout (SF1, VERIFY_DB_URI)")
    ap.add_argument("--scope", choices=["nolimit", "all"], default="nolimit",
                    help="nolimit (default) = só as queries SEM `LIMIT` próprio, o único teste com "
                         "informação · all = os 156 pares, inclusive os vacuosos")
    ap.add_argument("--budget", type=int, default=1800, help="statement_timeout por lado, em segundos")
    ap.add_argument("--out", default=".cache/_r2d1_full_resultset.json")
    ap.add_argument("--limit", type=int, help="corre só os N primeiros pares (piloto)")
    ap.add_argument("--dry-run", action="store_true", help="mostra o plano e sai, sem tocar no banco")
    ap.add_argument("--yes", action="store_true", help="confirma a execução após o preflight")
    a = ap.parse_args()

    pares = carregar()
    por_classe = defaultdict(int)
    for p in pares:
        por_classe[p["classe"]] += 1

    print("=== INVENTÁRIO (as 5 células da auditoria de aderência) ===")
    print(f"  pares distintos: {len(pares)}  (runs: {sum(p['runs'] for p in pares)})")
    for k, rotulo in (("lim_ord", "LIMIT+ORDER BY → VACUOSO"),
                      ("lim_noord", "LIMIT sem ORDER BY → mal-definido"),
                      ("nolimit", "sem LIMIT → O TESTE REAL")):
        print(f"    {por_classe[k]:3d}  {rotulo}")

    fila = [p for p in pares if p["grupo"] == a.group]
    if a.scope == "nolimit":
        fila = [p for p in fila if p["classe"] == "nolimit"]
    fila.sort(key=lambda p: p["par_id"])
    if a.limit:
        fila = fila[: a.limit]

    feitos = {}
    if os.path.exists(a.out):
        try:
            feitos = {r["par_id"]: r for r in json.load(open(a.out))}
        except Exception:
            feitos = {}
    fila = [p for p in fila if p["par_id"] not in feitos]

    print(f"\n=== FILA: grupo {a.group} · escopo {a.scope} ===")
    print(f"  a correr: {len(fila)}   (já feitos e retomados: {len(feitos)})")
    if a.group == "B":
        print("  ⚠️ grupo B = equivalência em SF1, NÃO em escala cheia. Declarar à parte no paper.")
    nf = sum(1 for p in fila if p["float_sensitive"])
    if nf:
        print(f"  ⚠️ {nf} destes têm float_sensitive_sf1_only (#17) ⇒ land PROVISIONAL. Contar à parte.")
    if not fila:
        print("  nada a fazer.")
        return
    if a.dry_run:
        for p in fila:
            print(f"    {p['par_id']}  {p['celula']:6s} {p['classe']:9s} runs={p['runs']}")
        return

    uri = os.getenv("VERIFY_DB_URI") if a.group == "B" else os.getenv("DB_URI")
    if not uri:
        sys.exit("⛔ falta DB_URI (ou VERIFY_DB_URI para o grupo B) no ambiente.")
    print("\n=== PREFLIGHT ===")
    preflight(uri, a.group, os.getenv("VERIFY_DB_URI"))
    if not a.yes:
        sys.exit("\n⛔ passe --yes para executar (o preflight passou).")

    from sqlalchemy import create_engine

    eng = create_engine(uri, pool_pre_ping=True)
    res = list(feitos.values())
    print(f"\n=== A CORRER {len(fila)} pares (budget {a.budget}s por lado) ===")
    for i, p in enumerate(fila, 1):
        t0 = time.time()
        # ⛔ Sem conexão partilhada aqui: `digest` e `amostra` abrem a sua. Ver o comentário em
        #    `digest` — a original em timeout abortava a transação e contaminava a reescrita.
        n_o, d_o, e_o = digest(eng, p["raw_sql"], a.budget)
        n_n, d_n, e_n = digest(eng, p["optimized_sql"], a.budget)
        if e_o or e_n:
            veredito = "erro"
            div = []
        elif n_o != n_n:
            veredito = "cardinalidade_difere"
            div = []
        elif d_o != d_n:
            # ⚠️ Pode ser FORMATAÇÃO (numeric vs float). Guardar amostra ALÉM da linha 100 —
            # é ali que vive a pergunta do revisor — para adjudicação MANUAL.
            veredito = "digest_difere"
            div = [{"original": o, "reescrita": r}
                   for o, r in zip(amostra(eng, p["raw_sql"], 100, 10, a.budget),
                                   amostra(eng, p["optimized_sql"], 100, 10, a.budget))
                   if o != r][:10]
        else:
            veredito = "igual"
            div = []
        p2 = {k: v for k, v in p.items() if k not in ("raw_sql", "optimized_sql")}
        p2 |= {"veredito": veredito, "n_original": n_o, "n_reescrita": n_n,
               "digest_original": d_o, "digest_reescrita": d_n,
               "erro_original": e_o, "erro_reescrita": e_n,
               "amostra_divergente": div, "segundos": round(time.time() - t0, 1)}
        res.append(p2)
        json.dump(res, open(a.out, "w"), indent=1, ensure_ascii=False)  # grava a cada par: retomável
        print(f"  [{i}/{len(fila)}] {p['par_id']} {p['celula']:6s} {veredito:22s} "
              f"n={n_o}/{n_n}  {p2['segundos']}s")

    print(f"\n=== RESUMO ({a.out}) ===")
    tot = defaultdict(int)
    for r in res:
        tot[r["veredito"]] += 1
    for k, v in sorted(tot.items(), key=lambda x: -x[1]):
        print(f"  {v:4d}  {k}")
    if tot["digest_difere"] or tot["cardinalidade_difere"]:
        print("\n⛔ NÃO reportar estes como 'não-equivalentes' sem olhar `amostra_divergente`:")
        print("   `numeric` e `double precision` com o mesmo valor renderizam diferente em ::text.")


if __name__ == "__main__":
    main()
