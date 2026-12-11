"""R2-D1 / R2-R1 — verification mode of the S=1 gate and revision trace metadata (EDBT 2027, #266).

WHAT THIS MODULE DOES. It centralizes three decisions that reviewer #2 asked to be made explicit:

  1. DIGEST MODE — `full_multiset` (the ENTIRE result set, ordered) vs `prefix_100` (the first
     100 rows, the gate of the v1 submission). Default: `full_multiset`. `prefix_100` only when
     requested EXPLICITLY, to reproduce v1 (`FULL_RESULT_CHECK=off`).
  2. SCALE — on which instance equivalence was established: the primary one (`SF20`) or the
     verification fallback (`SF1_fallback`). Answers R2-D2.
  3. σ PAIRING — a stable identifier of the strategy that the FIND produced and the WRITE
     consumed. Answers R2-R2(c): makes the paired audit protocol verifiable in the trace.

v1 REPRODUCIBILITY. The 2,014 traces in `.cache/` were recorded with `prefix_100` and
   are NOT touched. `FULL_RESULT_CHECK=off` reproduces the v1 gate BYTE-IDENTICALLY — the old
   `sample_hash` path was kept intact, not rewritten. New traces carry
   `verification_mode`, so they are never confused with the v1 ones.

WHAT THE MEASUREMENT ALREADY SAID ABOUT THIS (21/11/2026, `scripts/verify_full_resultset.py`): on
   the v1 corpus the change is EMPTY — 16 of the 19 TPC-DS queries with a land carry `LIMIT 100` +
   `ORDER BY` in the specification itself (≤100 rows by construction), the 2 without `LIMIT` return
   59 and 1 rows at SF20, and all of JOB is `SELECT MIN(...)` (1 row). Re-verified 23/23 pairs
   with an identical digest on the complete set. ⇒ The new default does NOT change any v1 result;
   it matters for the NEW workloads of the revision (SQLStorm), whose queries do not carry that ceiling.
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
    """Default ON. Turn it off only to reproduce v1: `FULL_RESULT_CHECK=off`.

    Absent ⇒ on. A value that is not explicitly "off/false/0/no" also turns it on —
       the weak mode has to be REQUESTED, never the result of a typo in `.env`.
    """
    v = os.getenv("FULL_RESULT_CHECK", "").strip().lower()
    return v not in ("0", "false", "off", "no")


def verification_mode(full: bool | None = None) -> str:
    full = full_result_check_enabled() if full is None else full
    return MODE_FULL if full else MODE_PREFIX


def scale_factor_label(sf1_fallback: bool) -> str:
    """The scale at which S=1 was established.

    The label of the PRIMARY instance comes from `PRIMARY_SCALE_LABEL` (default `SF20`), because
       IMDb/JOB has no scale factor: in those cells set `PRIMARY_SCALE_LABEL=full`.
       Do not let the default say `SF20` in an IMDb cell — it would be a false label in the trace.
    """
    if sf1_fallback:
        return SCALE_FALLBACK
    return os.getenv("PRIMARY_SCALE_LABEL", "SF20").strip() or "SF20"


def paired_strategy_id(strategy: str | None) -> str | None:
    """Stable identifier of σ: SHA-256[:12] of the natural-language strategy.

    Links the OUTPUT of the FIND to the INPUT of the WRITE. Same format as `query_hash`
       (`strategy_cache.py:102`), so the two can be cross-referenced.
    Hash of the UNMASKED strategy (the one the FIND produced). With `MASKING=on` the WRITE receives the
       masked version — which is a DETERMINISTIC function of this one, so the pair stays identified.
    Normalizes whitespace only; it does not normalize case or punctuation, because two
       strategies that differ in those ARE two different strategies for the model.
    """
    if not strategy or not strategy.strip():
        return None
    return hashlib.sha256(" ".join(strategy.split()).encode()).hexdigest()[:12]


def classify_own_limit(sql: str | None) -> str:
    """How the ORIGINAL query behaves with respect to its OWN `LIMIT` (not the gate's).

    `lim_ord`   → `LIMIT n` preceded by `ORDER BY`: ≤n rows, deterministic.
    `lim_noord` → `LIMIT n` WITHOUT `ORDER BY`: the query itself is non-deterministic — WHICH n rows
                  it returns is up to the plan. SQL-level equivalence is ill-defined.
    `nolimit`   → no `LIMIT` of its own: the only case in which a row 101 can exist.

    Same classifier as `scripts/verify_full_resultset.py`, so the new traces and the v1 audit
       speak the same language.
    """
    s = " ".join((sql or "").split()).lower().rstrip(";").strip()
    m = re.search(r"\blimit\s+(\d+)\s*$", s)
    if not m:
        return "nolimit"
    if re.search(r"\border\s+by\b", s[: m.start()][-400:]):
        return "lim_ord"
    # `LIMIT` without `ORDER BY` is only non-deterministic if there is MORE THAN ONE row to choose from.
    #    A SCALAR aggregate at the outer level (aggregate functions only, no GROUP BY) returns EXACTLY
    #    1 row ⇒ the `LIMIT` is a no-op and the result is deterministic. That is the case of TPC-DS q38
    #    (`select count(*) from (... intersect ...) hot_cust limit 100` → 1 row at SF20).
    #    The previous version only looked at the syntax and recorded `nondeterministic_own_limit=True` for it —
    #    a FALSE piece of metadata, and a false caveat that even made it into the text of §5.4.
    return "lim_scalar" if _is_scalar_aggregate(sql) else "lim_noord"


def _is_scalar_aggregate(sql: str | None) -> bool:
    """Does the outer SELECT return exactly 1 row? (aggregates only in the projection, no GROUP BY.)

    Conservative: any parse failure ⇒ False ⇒ the query stays marked `lim_noord`. When in doubt
       the trace over-warns, never under-warns.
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
    """Digest of the COMPLETE result set, as a MULTISET. Returns (md5_hex, n_rows).

    PRESERVES DUPLICATES AND NULLs: each row goes in once per occurrence (it is not a set), and
       `str(row)` renders NULL as `None` — distinct from the empty string.
    STREAMING: incremental hash, without materializing the list. The `prefix_100` path could do
       `fetchall()` because it had a ceiling of 100; here there is no ceiling.
    ASSUMES `rows` ALREADY in a total order — guaranteed by the positional `ORDER BY` on ALL columns
       of `_ordered_sample_sql`. That order is total up to IDENTICAL tuples, which are
       indistinguishable — so the digest is canonical for the multiset.
    `\\n` separator + count at the end: without them, ("ab","c") and ("a","bc") would collide.
    """
    h = hashlib.md5()
    n = 0
    for row in rows:
        h.update(str(row).encode())
        h.update(b"\n")
        n += 1
    h.update(f"#rows={n}".encode())
    return h.hexdigest(), n
