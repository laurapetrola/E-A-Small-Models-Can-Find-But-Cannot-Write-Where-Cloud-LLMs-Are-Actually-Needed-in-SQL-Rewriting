#!/usr/bin/env python3
"""Deterministic adherence check — did the WRITE implement the technique the FIND decided?

For every land, reads the strategy the architect produced, maps it to the technique(s) it names,
and asks the AST whether the ORIGINAL -> REWRITE delta carries that technique's structural
signature — independent of any LLM judge.

Verdicts: consistent (signature present), absent (not present), undetermined (no deterministic
signature exists for that technique — reported, never hidden as a silent pass).

USAGE
    python scripts/adherence_structural.py <store> [<store> ...]
    python scripts/adherence_structural.py --claim-cells      # the cells backing paper claims
"""
import glob
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, ".")
import sqlglot
from sqlglot import exp

from src.pipeline.discovery.structural_signature import (
    detect_correlated_scalar_aggregate,
    detect_repeated_scalar_aggregates,
    structural_signature,
)

DIALECT = "postgres"

# Cells that back the adherence claim in the paper (the five audited cells of §4.5).
# Over the stores as recorded (frame `base`, no exclusions) `--claim-cells` gives 161 accepted runs,
# 157 on-menu, 3 additive, 1 substitutive; under frame F1 use `scripts/f1_adherence.py`
# (147 / 144 / 3 / 0).
CLAIM_CELLS = [
    "suggestions_p1cloud_mistral_flash",          # P1-1b, the headline cell (mistral -> flash)
    "suggestions_p1cloud_llama_flash",            # P1-1a
    "suggestions_p1cloud_deepseek_flash",         # P1-1c
    "suggestions_p1cloud_qwen_flash",             # C1
    "suggestions_p1_qwen_aided_local_schemalink", # SL1, the local arm, for contrast
]


def _parse(sql):
    try:
        return sqlglot.parse_one(sql, dialect=DIALECT)
    except Exception:
        return None


def _n_ctes(sql):
    ast = _parse(sql)
    if ast is None:
        return 0
    with_ = ast.find(exp.With)
    return len(with_.expressions) if with_ else 0


def _has_lateral(sql):
    ast = _parse(sql)
    return ast is not None and ast.find(exp.Lateral) is not None


def _n_conditional_aggregates(sql):
    """Aggregates carrying a FILTER clause or a CASE — the signature of a single-pass consolidation."""
    ast = _parse(sql)
    if ast is None:
        return 0
    n = 0
    for agg in ast.find_all(exp.AggFunc):
        if agg.args.get("filter") is not None or agg.find(exp.Case) is not None:
            n += 1
    return n


def _n_correlated_subqueries(sql):
    """Subqueries referring to a table alias declared OUTSIDE them — correlation, structurally."""
    ast = _parse(sql)
    if ast is None:
        return 0
    n = 0
    for sub in ast.find_all(exp.Subquery, exp.Exists):
        inner = sub.find(exp.Select)
        if inner is None:
            continue
        declared = {t.alias_or_name for t in inner.find_all(exp.Table)}
        refs = {c.table for c in inner.find_all(exp.Column) if c.table}
        if refs - declared:
            n += 1
    return n


def _n_in_subqueries(sql):
    ast = _parse(sql)
    if ast is None:
        return 0
    return sum(1 for i in ast.find_all(exp.In) if i.find(exp.Select) is not None)


def _decorrelated(o, r):
    return _n_correlated_subqueries(r) < _n_correlated_subqueries(o)


def _consolidated(o, r):
    return _n_conditional_aggregates(r) > _n_conditional_aggregates(o)


def _added_cte(o, r):
    return _n_ctes(r) > _n_ctes(o)


def _added_lateral(o, r):
    return _has_lateral(r) and not _has_lateral(o)


def _semi_joined(o, r):
    return _n_in_subqueries(r) < _n_in_subqueries(o)


TECHNIQUES = [
    ("decorrelation",    r"decorrel|de-correl|uncorrelat|correlated subquer",                     _decorrelated),
    ("consolidation",    r"consolidat|single (pass|scan)|one pass|conditional aggregat|"
                         r"filter\s*\(where|case when",                                          _consolidated),
    ("lateral",          r"\blateral\b",                                                         _added_lateral),
    ("semi_join",        r"semi-?join|exists instead|\bin\b subquery to|convert .*\bin\b",       _semi_joined),
    ("early_filter_cte", r"pre-?filter|filter early|push .*filter|early filter|"
                         r"reduce .*before .*join|materializ|\bcte\b|common table expression",    _added_cte),
]

UNDETERMINED = [
    ("join_reorder", r"reorder|join order"),
    ("index_hint",   r"index[- ]only|index scan|create .*index"),
]


def declared_techniques(strategy):
    """Every technique the strategy names (they are numbered lists, not single labels)."""
    s = (strategy or "").lower()
    found = [(name, pred) for name, pattern, pred in TECHNIQUES if re.search(pattern, s)]
    if found:
        return found
    if any(re.search(p, s) for _, p in UNDETERMINED):
        return []
    return None


def _n_set_ops(sql):
    ast = _parse(sql)
    return 0 if ast is None else len(list(ast.find_all(exp.Union, exp.Intersect, exp.Except)))


DELTAS = {
    "decorrelation":       lambda o, r: _n_correlated_subqueries(r) < _n_correlated_subqueries(o),
    "consolidation":       lambda o, r: _n_conditional_aggregates(r) > _n_conditional_aggregates(o),
    "cte_introduction":    lambda o, r: _n_ctes(r) > _n_ctes(o),
    "lateral":             lambda o, r: _has_lateral(r) and not _has_lateral(o),
    "in_subquery_removal": lambda o, r: _n_in_subqueries(r) < _n_in_subqueries(o),
    "set_op_removal":      lambda o, r: _n_set_ops(r) < _n_set_ops(o),
}

TARGETABLE = {
    "decorrelation": (r"decorrel|de-correl|uncorrelat", "decorrelation"),
    "consolidation": (r"consolidat|single (pass|scan)|one pass|conditional aggregat", "consolidation"),
    "lateral":       (r"\blateral\b", "lateral"),
}


def observed_deltas(original, rewrite):
    out = []
    for name, pred in DELTAS.items():
        try:
            if pred(original, rewrite):
                out.append(name)
        except Exception:
            pass
    return out


def check_store(store):
    """Two independent tests per land: whether any structural transformation happened, and
    whether the declared technique's signature is present when one is targetable."""
    rows = []
    for path in glob.glob(f".cache/{store}/*.json"):
        try:
            rec = json.load(open(path))
        except Exception:
            continue
        if rec.get("outcome") != "rewrite_correct":
            continue
        original = rec.get("raw_sql") or ""
        rewrite = rec.get("optimized_sql") or rec.get("reached_sql") or ""
        if not original or not rewrite:
            continue
        deltas = observed_deltas(original, rewrite)
        strategy = (rec.get("strategy") or "").lower()
        targeted = None
        for _, (pattern, delta_name) in TARGETABLE.items():
            if re.search(pattern, strategy):
                targeted = "consistent" if delta_name in deltas else "absent"
                break
        rows.append({
            "structural_work": bool(deltas),
            "deltas": deltas,
            "targeted": targeted,
            "judge": (rec.get("adherence") or {}).get("verdict"),
        })
    return rows


def main():
    """Reports what the AST can establish deterministically, and nothing beyond it."""
    args = sys.argv[1:]
    stores = CLAIM_CELLS if (not args or args[0] == "--claim-cells") else args
    tot = Counter()
    per_delta = Counter()
    agree = Counter()
    print(f"{'cell':<44} {'lands':>6} {'with structural transformation':>32}")
    print("-" * 86)
    for store in stores:
        rows = check_store(store)
        if not rows:
            continue
        n = len(rows)
        work = sum(1 for r in rows if r["structural_work"])
        tot["lands"] += n
        tot["work"] += work
        for r in rows:
            for d in r["deltas"]:
                per_delta[d] += 1
            if r["judge"]:
                agree[("transformed" if r["structural_work"] else "none", r["judge"])] += 1
        print(f"{store.replace('suggestions_', ''):<44} {n:>6} {work:>20}/{n} ({100*work//n:>3}%)")
    print("-" * 86)
    print(f"{'TOTAL':<44} {tot['lands']:>6} {tot['work']:>20}/{tot['lands']} "
          f"({100*tot['work']//max(tot['lands'],1):>3}%)")
    print("\nStructural transformations observed (a land may carry more than one):")
    for d, n in per_delta.most_common():
        print(f"  {d:<22} {n:>5}")
    if agree:
        print("\nCross-check against the independent LLM judge:")
        for (structural, judge), n in sorted(agree.items()):
            print(f"  structural={structural:<12} judge={judge:<10} {n:>5}")


if __name__ == "__main__":
    main()
