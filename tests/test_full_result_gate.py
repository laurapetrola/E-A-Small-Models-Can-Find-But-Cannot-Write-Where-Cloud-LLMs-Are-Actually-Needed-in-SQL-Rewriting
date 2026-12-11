"""R2-D1 (revisão EDBT 2027, #266) — o gate S=1 tem de rejeitar divergência DEPOIS da linha 100.

O revisor #2: *"Two outputs can have the same cardinality and prefix but differ in row 101 or
later."* Estes testes constroem exatamente esse caso e provam as DUAS coisas que a resposta precisa:

  1. o gate da v1 (`prefix_100`) NÃO vê a diferença — o revisor tem razão sobre o mecanismo;
  2. o gate novo (`full_multiset`) VÊ — e rejeita (S=0).

⭐ Os testes de banco usam uma CTE recursiva: ⛔ não criam tabela, não escrevem, correm em qualquer
   servidor. Saltam (skip) se o servidor não responder — ⛔ nunca passam em silêncio sem banco.
   URIs: `TEST_PG_URI` / `TEST_MYSQL_URI`; sem elas, tenta-se o `VERIFY_DB_URI` do `.env` e a URI
   documentada do `tpcds-mysql`.
"""
from __future__ import annotations

import hashlib
import json
import os
from unittest import mock

import pytest

from src.pipeline import verification as V

# ── o caso do revisor: 150 linhas, iguais até à 100, a 101 difere só numa coluna ───────────
N, ROW_DIVERGE = 150, 101


def _rows(diverge: bool) -> list[tuple]:
    return [(i, "X" if (diverge and i == ROW_DIVERGE) else "v") for i in range(1, N + 1)]


def _v1_prefix_digest(rows: list[tuple]) -> str:
    """A fórmula EXATA do gate da v1 (`postgres.py`/`mysql.py`, caminho `prefix_100`)."""
    return hashlib.md5(json.dumps(sorted(str(r) for r in rows[:V.PREFIX_N])).encode()).hexdigest()


# ═════════════════════════════════════════════════════════════════════════════════════════
# 1. Python puro — o mecanismo
# ═════════════════════════════════════════════════════════════════════════════════════════

def test_row101_v1_prefix_is_blind():
    """⭐ O revisor tem razão sobre a v1: o prefixo de 100 é IGUAL nos dois result-sets."""
    a, b = _rows(False), _rows(True)
    assert len(a) == len(b) == N                       # mesma cardinalidade (a camada 2 também passa)
    assert _v1_prefix_digest(a) == _v1_prefix_digest(b)


def test_row101_full_multiset_rejects():
    """⭐ O gate novo vê a linha 101 e REJEITA."""
    da, na = V.full_multiset_digest(_rows(False))
    db, nb = V.full_multiset_digest(_rows(True))
    assert na == nb == N
    assert da != db


def test_full_multiset_accepts_identical():
    """⛔ Sem falso S≠1: result-sets idênticos dão digest idêntico."""
    assert V.full_multiset_digest(_rows(False)) == V.full_multiset_digest(_rows(False))


@pytest.mark.parametrize("a,b,porque", [
    ([(1,), (1,)], [(1,)], "duplicados contam — é MULTIconjunto, não conjunto"),
    ([(None,)], [("",)], "NULL é distinto de string vazia"),
    ([("ab",), ("c",)], [("a",), ("bc",)], "o separador impede colisão por concatenação"),
    ([], [(1,)], "vazio é distinto de não-vazio"),
])
def test_full_multiset_semantics(a, b, porque):
    assert V.full_multiset_digest(a)[0] != V.full_multiset_digest(b)[0], porque


def test_digest_is_streaming_not_materializing():
    """⭐ Consome um GERADOR sem o materializar — o modo completo não tem teto de linhas."""
    gen = (r for r in _rows(False))
    digest, n = V.full_multiset_digest(gen)
    assert n == N and len(digest) == 32


# ═════════════════════════════════════════════════════════════════════════════════════════
# 2. Compatibilidade retroativa — a v1 reproduz BYTE-IDÊNTICA
# ═════════════════════════════════════════════════════════════════════════════════════════

def _fake_conn(ncols: int):
    conn = mock.MagicMock()
    conn.execute.return_value.keys.return_value = [f"c{i}" for i in range(ncols)]
    return conn


def test_ordered_sample_sql_v1_byte_identical():
    """⛔ Os chamadores da v1 passam `100`: o SQL tem de sair IGUAL ao de antes da mudança."""
    from src.pipeline.backends.relational.sql import SQLBackend
    sql = SQLBackend._ordered_sample_sql(None, _fake_conn(3), "SELECT a,b,c FROM t", 100)
    assert sql == "SELECT * FROM (SELECT a,b,c FROM t) AS _sample ORDER BY 1, 2, 3 LIMIT 100"


def test_ordered_sample_sql_full_has_no_limit():
    from src.pipeline.backends.relational.sql import SQLBackend
    sql = SQLBackend._ordered_sample_sql(None, _fake_conn(3), "SELECT a,b,c FROM t", None)
    assert sql == "SELECT * FROM (SELECT a,b,c FROM t) AS _sample ORDER BY 1, 2, 3"
    assert "LIMIT" not in sql.upper()


@pytest.mark.parametrize("valor,esperado", [
    (None, True), ("", True), ("on", True), ("1", True), ("lixo", True),   # ⛔ typo NÃO desliga
    ("off", False), ("false", False), ("0", False), ("no", False), ("OFF", False),
])
def test_flag_default_on_and_explicit_off(monkeypatch, valor, esperado):
    """O modo fraco tem de ser PEDIDO. Ausência ou typo ⇒ `full_multiset`."""
    if valor is None:
        monkeypatch.delenv("FULL_RESULT_CHECK", raising=False)
    else:
        monkeypatch.setenv("FULL_RESULT_CHECK", valor)
    assert V.full_result_check_enabled() is esperado
    assert V.verification_mode() == (V.MODE_FULL if esperado else V.MODE_PREFIX)


# ═════════════════════════════════════════════════════════════════════════════════════════
# 3. Metadados do trace (R2-D2, R2-R2(c))
# ═════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("sql,classe", [
    ("SELECT a FROM t ORDER BY a LIMIT 100", "lim_ord"),
    ("SELECT a FROM (SELECT a FROM t) x LIMIT 100", "lim_noord"),   # ⛔ não-determinística
    ("SELECT MIN(a) FROM t", "nolimit"),
    ("select a from t order by a desc\n limit 100 ;", "lim_ord"),
    # ⭐ a TPC-DS q38: LIMIT sem ORDER BY, mas count(*) escalar ⇒ 1 linha ⇒ DETERMINÍSTICA
    ("select count(*) from (select distinct a from t intersect select distinct a from u) h limit 100",
     "lim_scalar"),
    ("SELECT MIN(a) AS x, MAX(b) FROM t LIMIT 100", "lim_scalar"),
    ("SELECT a, COUNT(*) FROM t GROUP BY a LIMIT 100", "lim_noord"),   # GROUP BY ⇒ várias linhas
])
def test_classify_own_limit(sql, classe):
    assert V.classify_own_limit(sql) == classe


def test_paired_strategy_id_stable_and_whitespace_only():
    s = "Pre-aggregate the fact table before joining the dimension."
    assert V.paired_strategy_id(s) == V.paired_strategy_id("  " + s.replace(" ", "\n  ") + " ")
    assert V.paired_strategy_id(s) != V.paired_strategy_id(s.lower())   # caixa CONTA
    assert len(V.paired_strategy_id(s)) == 12
    assert V.paired_strategy_id(None) is None and V.paired_strategy_id("   ") is None


def test_scale_factor_label(monkeypatch):
    monkeypatch.delenv("PRIMARY_SCALE_LABEL", raising=False)
    assert V.scale_factor_label(False) == "SF20"
    assert V.scale_factor_label(True) == "SF1_fallback"
    monkeypatch.setenv("PRIMARY_SCALE_LABEL", "full")        # células IMDb/JOB
    assert V.scale_factor_label(False) == "full"


def test_executor_metadata_is_pure():
    """⭐ Função pura: descreve como o veredito foi obtido, ⛔ não o pode mudar."""
    from src.pipeline.nodes.executor import _verification_metadata
    m = _verification_metadata({"strategy": "Decorrelate the subquery."},
                               "SELECT a FROM t ORDER BY a LIMIT 100", sf1_adjudicated=True)
    assert set(m) == {"verification_mode", "scale_factor", "paired_strategy_id",
                      "order_by_class", "nondeterministic_own_limit"}
    assert m["scale_factor"] == "SF1_fallback"
    assert m["order_by_class"] == "lim_ord" and m["nondeterministic_own_limit"] is False


# ═════════════════════════════════════════════════════════════════════════════════════════
# 4. Ponta a ponta no banco REAL — PostgreSQL e MySQL
# ═════════════════════════════════════════════════════════════════════════════════════════

def _env_file_value(key: str) -> str | None:
    try:
        for line in open(".env"):
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def _uri(engine: str) -> str | None:
    if engine == "postgres":
        return os.getenv("TEST_PG_URI") or _env_file_value("VERIFY_DB_URI")
    return os.getenv("TEST_MYSQL_URI")


def _query(diverge: bool) -> str:
    """150 linhas geradas, a 101.ª difere só na 2.ª coluna. ⛔ Sem tabela, sem escrita."""
    tag = f"CASE WHEN i = {ROW_DIVERGE} THEN 'X' ELSE 'v' END" if diverge else "'v'"
    return (f"WITH RECURSIVE s(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM s WHERE i < {N}) "
            f"SELECT i, {tag} AS tag FROM s")


def _backend(engine: str):
    if engine == "postgres":
        from src.pipeline.backends.relational.postgres.postgres import PostgresBackend
        return PostgresBackend()
    from src.pipeline.backends.relational.mysql.mysql import MySQLBackend
    return MySQLBackend()


@pytest.mark.parametrize("engine", ["postgres", "mysql"])
def test_row101_end_to_end_on_real_db(engine):
    uri = _uri(engine)
    if not uri:
        pytest.skip(f"sem URI de {engine}")
    from sqlalchemy import create_engine, text
    try:
        with create_engine(uri).connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as e:
        pytest.skip(f"{engine} inalcançável: {str(e).splitlines()[0][:90]}")

    b = _backend(engine)
    igual, diverge = _query(False), _query(True)

    # ── v1 (`prefix_100`): CEGA para a linha 101 — reproduz a fraqueza que o revisor aponta
    p_ok, e1 = b.sample_hash(igual, uri=uri, full_result_check=False)
    p_dv, e2 = b.sample_hash(diverge, uri=uri, full_result_check=False)
    assert not e1 and not e2, (e1, e2)
    assert p_ok == p_dv, "a v1 devia ser cega à linha 101 (é o que o revisor aponta)"

    # ── novo (`full_multiset`): VÊ a linha 101 ⇒ S=0
    f_ok, e3 = b.sample_hash(igual, uri=uri, full_result_check=True)
    f_dv, e4 = b.sample_hash(diverge, uri=uri, full_result_check=True)
    assert not e3 and not e4, (e3, e4)
    assert f_ok != f_dv, "o gate completo TEM de rejeitar divergência na linha 101"

    # ── ⛔ e sem falso S≠1: a mesma query duas vezes dá o mesmo digest completo
    f_ok2, _ = b.sample_hash(igual, uri=uri, full_result_check=True)
    assert f_ok == f_ok2
