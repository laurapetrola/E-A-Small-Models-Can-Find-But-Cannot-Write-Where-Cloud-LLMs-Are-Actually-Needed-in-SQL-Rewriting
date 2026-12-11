"""R2-D1 / R2-R1 — modo de verificação do gate S=1 e metadados de trace da revisão (EDBT 2027, #266).

⭐ O QUE ESTE MÓDULO FAZ. Centraliza três decisões que o revisor #2 pediu explícitas:

  1. MODO DO DIGEST — `full_multiset` (o result-set INTEIRO, ordenado) vs `prefix_100` (as 100
     primeiras, o gate da submissão v1). Default: `full_multiset`. ⛔ `prefix_100` só quando se
     pede EXPLICITAMENTE, para reproduzir a v1 (`FULL_RESULT_CHECK=off`).
  2. ESCALA — em que instância a equivalência foi estabelecida: a primária (`SF20`) ou o
     fallback de verificação (`SF1_fallback`). Responde ao R2-D2.
  3. PAREAMENTO σ — um identificador estável da estratégia que o FIND produziu e o WRITE
     consumiu. Responde ao R2-R2(c): torna o protocolo de auditoria pareado verificável no trace.

⛔⛔ REPRODUTIBILIDADE DA v1. Os 2.014 traces em `.cache/` foram gravados com `prefix_100` e
   ⛔ NÃO são tocados. `FULL_RESULT_CHECK=off` reproduz o gate da v1 BYTE-IDÊNTICO — o caminho
   antigo de `sample_hash` foi mantido intacto, não reescrito. Os traces novos levam
   `verification_mode`, por isso nunca se confundem com os da v1.

⚠️ O QUE A MEDIÇÃO JÁ DISSE SOBRE ISTO (21/11/2026, `scripts/verify_full_resultset.py`): no
   corpus da v1 a mudança é VAZIA — 16 das 19 queries TPC-DS com land trazem `LIMIT 100` +
   `ORDER BY` na própria especificação (≤100 linhas por construção), as 2 sem `LIMIT` devolvem
   59 e 1 linhas em SF20, e todo o JOB é `SELECT MIN(...)` (1 linha). Re-verificados 23/23 pares
   com digest idêntico no conjunto completo. ⇒ O default novo NÃO altera nenhum resultado da v1;
   ele importa para as cargas NOVAS da revisão (SQLStorm), cujas queries não trazem esse teto.
"""
from __future__ import annotations

import hashlib
import os
import re

MODE_FULL = "full_multiset"
MODE_PREFIX = "prefix_100"
PREFIX_N = 100

SCALE_FALLBACK = "SF1_fallback"


def full_result_check_enabled() -> bool:
    """Default LIGADO. ⛔ Desligar só para reproduzir a v1: `FULL_RESULT_CHECK=off`.

    ⚠️ Ausente ⇒ ligado. Um valor que não seja explicitamente "off/false/0/no" também liga —
       o modo fraco tem de ser PEDIDO, nunca o resultado de um typo no `.env`.
    """
    v = os.getenv("FULL_RESULT_CHECK", "").strip().lower()
    return v not in ("0", "false", "off", "no")


def verification_mode(full: bool | None = None) -> str:
    full = full_result_check_enabled() if full is None else full
    return MODE_FULL if full else MODE_PREFIX


def scale_factor_label(sf1_fallback: bool) -> str:
    """A escala em que o S=1 foi estabelecido.

    ⚠️ O rótulo da instância PRIMÁRIA vem de `PRIMARY_SCALE_LABEL` (default `SF20`), porque o
       IMDb/JOB não tem fator de escala: nessas células defina `PRIMARY_SCALE_LABEL=full`.
       ⛔ Não deixar o default dizer `SF20` numa célula de IMDb — seria um rótulo falso no trace.
    """
    if sf1_fallback:
        return SCALE_FALLBACK
    return os.getenv("PRIMARY_SCALE_LABEL", "SF20").strip() or "SF20"


def paired_strategy_id(strategy: str | None) -> str | None:
    """Identificador estável de σ: SHA-256[:12] da estratégia em linguagem natural.

    ⭐ Liga o OUTPUT do FIND ao INPUT do WRITE. Mesmo formato do `query_hash`
       (`strategy_cache.py:102`), para se poder cruzar os dois.
    ⚠️ Hash da estratégia NÃO mascarada (a que o FIND produziu). Com `MASKING=on` o WRITE recebe a
       versão mascarada — que é função DETERMINÍSTICA desta, logo o par continua identificado.
    ⚠️ Normaliza só espaço em branco; ⛔ não normaliza caixa nem pontuação, porque duas
       estratégias que diferem nisso SÃO duas estratégias diferentes para o modelo.
    """
    if not strategy or not strategy.strip():
        return None
    return hashlib.sha256(" ".join(strategy.split()).encode()).hexdigest()[:12]


def classify_own_limit(sql: str | None) -> str:
    """Como a query ORIGINAL se comporta quanto ao seu PRÓPRIO `LIMIT` (não o do gate).

    `lim_ord`   → `LIMIT n` com `ORDER BY` antes: ≤n linhas, determinístico.
    `lim_noord` → `LIMIT n` SEM `ORDER BY`: ⛔ a própria query é não-determinística — QUAIS n linhas
                  devolve é escolha do plano. Equivalência a nível de SQL é mal-definida.
    `nolimit`   → sem `LIMIT` próprio: o único caso em que pode existir linha 101.

    ⭐ Mesmo classificador de `scripts/verify_full_resultset.py`, para os traces novos e a auditoria
       da v1 falarem a mesma língua.
    """
    s = " ".join((sql or "").split()).lower().rstrip(";").strip()
    m = re.search(r"\blimit\s+(\d+)\s*$", s)
    if not m:
        return "nolimit"
    if re.search(r"\border\s+by\b", s[: m.start()][-400:]):
        return "lim_ord"
    # ⛔⛔ `LIMIT` sem `ORDER BY` só é não-determinístico se houver MAIS DE UMA linha por onde escolher.
    #    Um agregado ESCALAR no nível de fora (só funções de agregação, sem GROUP BY) devolve EXATAMENTE
    #    1 linha ⇒ o `LIMIT` é um no-op e o resultado é determinístico. É o caso da TPC-DS q38
    #    (`select count(*) from (... intersect ...) hot_cust limit 100` → 1 linha em SF20).
    #    A versão anterior olhava só a sintaxe e gravava `nondeterministic_own_limit=True` para ela —
    #    um metadado FALSO, e uma ressalva falsa que chegou a ir para o texto do §5.4.
    return "lim_scalar" if _is_scalar_aggregate(sql) else "lim_noord"


def _is_scalar_aggregate(sql: str | None) -> bool:
    """O SELECT de fora devolve exatamente 1 linha? (só agregados na projeção, sem GROUP BY.)

    ⚠️ Conservador: qualquer falha de parse ⇒ False ⇒ a query continua marcada `lim_noord`. Na dúvida
       o trace sobre-avisa, ⛔ nunca sub-avisa.
    """
    try:
        import sqlglot
        from sqlglot import exp
        ast = sqlglot.parse_one(sql or "", dialect="postgres")
        sel = ast if isinstance(ast, exp.Select) else ast.find(exp.Select)
        if sel is None or sel.args.get("group") or not sel.expressions:
            return False
        def _agg(e):
            e = e.this if isinstance(e, exp.Alias) else e
            return isinstance(e, exp.AggFunc)
        return all(_agg(e) for e in sel.expressions)
    except Exception:
        return False


def full_multiset_digest(rows) -> tuple[str, int]:
    """Digest do result-set COMPLETO, como MULTICONJUNTO. Devolve (md5_hex, n_linhas).

    ⭐ PRESERVA DUPLICADOS E NULLs: cada linha entra uma vez por ocorrência (não é um conjunto), e
       `str(row)` rende NULL como `None` — distinto de string vazia.
    ⭐ STREAMING: hash incremental, ⛔ sem materializar a lista. O caminho `prefix_100` podia fazer
       `fetchall()` porque tinha teto de 100; aqui não há teto.
    ⚠️ PRESSUPÕE `rows` JÁ em ordem total — garantida pelo `ORDER BY` posicional em TODAS as colunas
       de `_ordered_sample_sql`. Essa ordem é total a menos de tuplos IDÊNTICOS, que são
       indistinguíveis — logo o digest é canónico para o multiconjunto.
    ⚠️ Separador `\\n` + contagem no fim: sem eles, ("ab","c") e ("a","bc") colidiriam.
    """
    h = hashlib.md5()
    n = 0
    for row in rows:
        h.update(str(row).encode())
        h.update(b"\n")
        n += 1
    h.update(f"#rows={n}".encode())
    return h.hexdigest(), n
