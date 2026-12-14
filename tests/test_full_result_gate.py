"""R2-D1 (EDBT 2027 revision, #266) — the S=1 gate must reject divergence AFTER row 100.

Reviewer #2: *"Two outputs can have the same cardinality and prefix but differ in row 101 or
later."* These tests build exactly that case and prove the TWO things the response needs:

  1. the v1 gate (`prefix_100`) does NOT see the difference — the reviewer is right about the mechanism;
  2. the new gate (`full_multiset`) DOES — and rejects it (S=0).

The database tests use a recursive CTE: they do not create tables, do not write, and run on any
   server. They skip if the server does not respond — they never pass silently without a database.
   URIs: `TEST_PG_URI` / `TEST_MYSQL_URI`; without them, the `VERIFY_DB_URI` from `.env` and the
   documented `tpcds-mysql` URI are tried.
"""
from __future__ import annotations

import hashlib
import json
import os
from unittest import mock

import pytest

from src.pipeline import verification as V

# ── the reviewer's case: 150 rows, equal up to row 100, row 101 differs in a single column ───────────
N, ROW_DIVERGE = 150, 101


def _rows(diverge: bool) -> list[tuple]:
    return [(i, "X" if (diverge and i == ROW_DIVERGE) else "v") for i in range(1, N + 1)]


def _v1_prefix_digest(rows: list[tuple]) -> str:
    """The EXACT formula of the v1 gate (`postgres.py`/`mysql.py`, `prefix_100` path)."""
    return hashlib.md5(json.dumps(sorted(str(r) for r in rows[:V.PREFIX_N])).encode()).hexdigest()


# ═════════════════════════════════════════════════════════════════════════════════════════
# 1. Pure Python — the mechanism
# ═════════════════════════════════════════════════════════════════════════════════════════

def test_row101_v1_prefix_is_blind():
    """The reviewer is right about v1: the 100-row prefix is EQUAL in both result sets."""
    a, b = _rows(False), _rows(True)
    assert len(a) == len(b) == N                       # same cardinality (layer 2 passes too)
    assert _v1_prefix_digest(a) == _v1_prefix_digest(b)


def test_row101_full_multiset_rejects():
    """The new gate sees row 101 and REJECTS it."""
    da, na = V.full_multiset_digest(_rows(False))
    db, nb = V.full_multiset_digest(_rows(True))
    assert na == nb == N
    assert da != db


def test_full_multiset_accepts_identical():
    """No false S≠1: identical result sets give an identical digest."""
    assert V.full_multiset_digest(_rows(False)) == V.full_multiset_digest(_rows(False))


@pytest.mark.parametrize("a,b,reason", [
    ([(1,), (1,)], [(1,)], "duplicates count — it is a MULTIset, not a set"),
    ([(None,)], [("",)], "NULL is distinct from the empty string"),
    ([("ab",), ("c",)], [("a",), ("bc",)], "the separator prevents collisions by concatenation"),
    ([], [(1,)], "empty is distinct from non-empty"),
])
def test_full_multiset_semantics(a, b, reason):
    assert V.full_multiset_digest(a)[0] != V.full_multiset_digest(b)[0], reason


def test_digest_is_streaming_not_materializing():
    """Consumes a GENERATOR without materializing it — the complete mode has no row ceiling."""
    gen = (r for r in _rows(False))
    digest, n = V.full_multiset_digest(gen)
    assert n == N and len(digest) == 32


# ═════════════════════════════════════════════════════════════════════════════════════════
# 2. Backward compatibility — v1 reproduces BYTE-IDENTICALLY
# ═════════════════════════════════════════════════════════════════════════════════════════

def _fake_conn(ncols: int):
    conn = mock.MagicMock()
    conn.execute.return_value.keys.return_value = [f"c{i}" for i in range(ncols)]
    return conn


def test_ordered_sample_sql_v1_byte_identical():
    """v1 callers pass `100`: the SQL must come out IDENTICAL to before the change."""
    from src.pipeline.backends.relational.sql import SQLBackend
    sql = SQLBackend._ordered_sample_sql(None, _fake_conn(3), "SELECT a,b,c FROM t", 100)
    assert sql == "SELECT * FROM (SELECT a,b,c FROM t) AS _sample ORDER BY 1, 2, 3 LIMIT 100"


def test_ordered_sample_sql_full_has_no_limit():
    from src.pipeline.backends.relational.sql import SQLBackend
    sql = SQLBackend._ordered_sample_sql(None, _fake_conn(3), "SELECT a,b,c FROM t", None)
    assert sql == "SELECT * FROM (SELECT a,b,c FROM t) AS _sample ORDER BY 1, 2, 3"
    assert "LIMIT" not in sql.upper()


@pytest.mark.parametrize("value,expected", [
    (None, True), ("", True), ("on", True), ("1", True), ("garbage", True),   # a typo does NOT turn it off
    ("off", False), ("false", False), ("0", False), ("no", False), ("OFF", False),
])
def test_flag_default_on_and_explicit_off(monkeypatch, value, expected):
    """The weak mode has to be REQUESTED. Absence or typo ⇒ `full_multiset`."""
    if value is None:
        monkeypatch.delenv("FULL_RESULT_CHECK", raising=False)
    else:
        monkeypatch.setenv("FULL_RESULT_CHECK", value)
    assert V.full_result_check_enabled() is expected
    assert V.verification_mode() == (V.MODE_FULL if expected else V.MODE_PREFIX)


# ═════════════════════════════════════════════════════════════════════════════════════════
# 3. Trace metadata (R2-D2, R2-R2(c))
# ═════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("sql,expected_class", [
    ("SELECT a FROM t ORDER BY a LIMIT 100", "lim_ord"),
    ("SELECT a FROM (SELECT a FROM t) x LIMIT 100", "lim_noord"),   # non-deterministic
    ("SELECT MIN(a) FROM t", "nolimit"),
    ("select a from t order by a desc\n limit 100 ;", "lim_ord"),
    # TPC-DS q38: LIMIT without ORDER BY, but scalar count(*) ⇒ 1 row ⇒ DETERMINISTIC
    ("select count(*) from (select distinct a from t intersect select distinct a from u) h limit 100",
     "lim_scalar"),
    ("SELECT MIN(a) AS x, MAX(b) FROM t LIMIT 100", "lim_scalar"),
    ("SELECT a, COUNT(*) FROM t GROUP BY a LIMIT 100", "lim_noord"),   # GROUP BY ⇒ several rows
])
def test_classify_own_limit(sql, expected_class):
    assert V.classify_own_limit(sql) == expected_class


def test_paired_strategy_id_stable_and_whitespace_only():
    s = "Pre-aggregate the fact table before joining the dimension."
    assert V.paired_strategy_id(s) == V.paired_strategy_id("  " + s.replace(" ", "\n  ") + " ")
    assert V.paired_strategy_id(s) != V.paired_strategy_id(s.lower())   # case COUNTS
    assert len(V.paired_strategy_id(s)) == 12
    assert V.paired_strategy_id(None) is None and V.paired_strategy_id("   ") is None


def test_scale_factor_label(monkeypatch):
    monkeypatch.delenv("PRIMARY_SCALE_LABEL", raising=False)
    assert V.scale_factor_label(False) == "SF20"
    assert V.scale_factor_label(True) == "SF1_fallback"
    monkeypatch.setenv("PRIMARY_SCALE_LABEL", "full")        # IMDb/JOB cells
    assert V.scale_factor_label(False) == "full"


def test_executor_metadata_is_pure():
    """Pure function: describes how the verdict was obtained, it cannot change it."""
    from src.pipeline.nodes.executor import _verification_metadata
    m = _verification_metadata({"strategy": "Decorrelate the subquery."},
                               "SELECT a FROM t ORDER BY a LIMIT 100", sf1_adjudicated=True)
    assert set(m) == {"verification_mode", "scale_factor", "paired_strategy_id",
                      "order_by_class", "nondeterministic_own_limit"}
    assert m["scale_factor"] == "SF1_fallback"
    assert m["order_by_class"] == "lim_ord" and m["nondeterministic_own_limit"] is False


# ═════════════════════════════════════════════════════════════════════════════════════════
# 4. End to end on the REAL database — PostgreSQL and MySQL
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
    """150 generated rows, row 101 differs only in the 2nd column. No table, no writes."""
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
        pytest.skip(f"no URI for {engine}")
    from sqlalchemy import create_engine, text
    try:
        with create_engine(uri).connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as e:
        pytest.skip(f"{engine} unreachable: {str(e).splitlines()[0][:90]}")

    b = _backend(engine)
    equal, diverge = _query(False), _query(True)

    # ── v1 (`prefix_100`): BLIND to row 101 — reproduces the weakness the reviewer points out
    p_ok, e1 = b.sample_hash(equal, uri=uri, full_result_check=False)
    p_dv, e2 = b.sample_hash(diverge, uri=uri, full_result_check=False)
    assert not e1 and not e2, (e1, e2)
    assert p_ok == p_dv, "v1 should be blind to row 101 (that is what the reviewer points out)"

    # ── new (`full_multiset`): SEES row 101 ⇒ S=0
    f_ok, e3 = b.sample_hash(equal, uri=uri, full_result_check=True)
    f_dv, e4 = b.sample_hash(diverge, uri=uri, full_result_check=True)
    assert not e3 and not e4, (e3, e4)
    assert f_ok != f_dv, "the complete gate MUST reject divergence at row 101"

    # ── and no false S≠1: the same query twice gives the same complete digest
    f_ok2, _ = b.sample_hash(equal, uri=uri, full_result_check=True)
    assert f_ok == f_ok2
