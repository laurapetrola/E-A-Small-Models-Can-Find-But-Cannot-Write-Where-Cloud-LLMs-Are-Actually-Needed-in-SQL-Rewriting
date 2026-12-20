#!/usr/bin/env python3
"""Status of a cell — counts runs the SAME way `--resume` counts them.

A real run is a record with a writer (or the raw arm, where there is no writer by construction).
A baseline timeout is a file on disk, NOT a run.

USAGE
    python scripts/cell_status.py <cell> [<cell> ...]
"""
import glob
import json
import re
import os
import sys
from collections import Counter, defaultdict

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from src.pipeline.discovery.suggestion_store import _query_hash  # noqa: E402


def qnames():
    out = {}
    for f in glob.glob("queries/*/*/*.json"):
        try:
            d = json.load(open(f))
            s = d.get("sql") or d.get("query") or ""
            if s:
                out[_query_hash(s)[:8]] = os.path.basename(f).replace(".json", "")
        except Exception:
            pass
    return out


def _first_n(runs, n):
    """The first N real runs of a query, in chronological order."""
    return sorted(runs, key=lambda r: r.get("timestamp") or "")[:n]


CORPUS_P1 = set(
    "q1 q3 q5 q7 q9 q11 q18 q25 q27 q30 q38 q40 q50 q51 q63 q67 q69 q73 q81 q85 q96".split()
)


def mechanics_cause(errs):
    """Splits EXECUTION TIMEOUT (valid SQL that doesn't finish) from INVALID SQL."""
    t = " | ".join(str(e) for e in (errs or [])).lower()
    if "duplicate_attempt" in t:
        return "repeated rejected rewrite"
    if re.search(r"3024|maximum statement execution time|statement timeout|canceling statement", t):
        return "execution timeout"
    if re.search(r"1146|unknown table|unknown sources|does not exist|undefined ?table|"
                 r"missing from.clause", t):
        return "nonexistent source"
    if re.search(r"1054|unknown column|undefined ?column", t):
        return "nonexistent column"
    if re.search(r"1064|syntax error", t):
        return "syntax"
    if re.search(r"1055|only_full_group_by", t):
        return "only_full_group_by"
    return "other / no message"


def outside_corpus(queries):
    """The TPC-DS queries present that do NOT belong to the P1 corpus."""
    return sorted(
        q for q in queries
        if q.startswith("q") and q[1:].isdigit() and q not in CORPUS_P1
    )


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    first_n = None
    for i, a in enumerate(sys.argv):
        if a == "--first-n" and i + 1 < len(sys.argv):
            first_n = int(sys.argv[i + 1])
            args = [x for x in args if x != sys.argv[i + 1]]
    if not args:
        sys.exit("usage: python scripts/cell_status.py [--first-n N] <cell> [...]")
    names = qnames()
    for cell in args:
        real = defaultdict(list)
        timeouts = Counter()
        for f in glob.glob(f".cache/suggestions_{cell}/*.json"):
            try:
                r = json.load(open(f))
            except Exception:
                continue
            if not r.get("outcome"):
                continue
            q = names.get(r["query_hash"][:8], "?")
            if r.get("outcome") == "timeout" and not r.get("writer"):
                timeouts[q] += 1
            else:
                real[q].append(r)
        if first_n:
            real = defaultdict(list, {q: _first_n(v, first_n) for q, v in real.items()})
        if not real:
            print(f"\n  {cell}: no runs")
            continue
        _cfg = Counter()
        for _v in real.values():
            for _r in _v:
                _cfg[(_r.get("model"), _r.get("writer"))] += 1
        if len(_cfg) > 1:
            _dom, _dn = _cfg.most_common(1)[0]
            print(f"\n  {cell}: MIXED CONFIG — {len(_cfg)} distinct (model, writer) combinations")
            for (_m, _w), _c in _cfg.most_common():
                _mark = "  ← dominant" if (_m, _w) == _dom else "  MINORITY"
                print(f"       {_c:>4}x  model={_m}")
                print(f"             writer={_w}{_mark}")
            print("     A cell must measure ONE configuration. Before reporting, move the")
            print("     minority ones to .cache/_quarantine_mixed_regime/ — otherwise the number mixes")
            print("     regimes and the axis the cell exists to measure gets contaminated.")

        _outside = outside_corpus(real)
        if _outside and len(_outside) == len(real):
            print(f"\n  {cell}: cell from ANOTHER corpus ({', '.join(_outside)}) — not from P1.")
            print("     Do not compare with P1 cells: different query sets.")
        elif _outside:
            _n = sum(len(real[q]) for q in _outside)
            print(f"\n  {cell}: MIXTURE — {_n} runs on queries outside the corpus: {', '.join(_outside)}")
            print("     The numbers below INCLUDE these runs. Before comparing this cell with")
            print("     another, move them to .cache/_quarantine_p2_off_corpus/ — otherwise the comparison")
            print("     is between different query sets (documentation/fixed_bugs.md #20).")
        tot = sum(len(v) for v in real.values())
        reach = sum(1 for v in real.values() if any(x["outcome"] == "rewrite_correct" for x in v))
        oc = Counter(x["outcome"] for v in real.values() for x in v)

        n_typ = Counter(len(v) for v in real.values()).most_common(1)[0][0]
        line = f"     {tot} REAL runs across {len(real)} queries · reach {reach}"
        if n_typ >= 5:
            cons = sum(1 for v in real.values()
                       if sum(1 for x in v if x["outcome"] == "rewrite_correct") >= 3)
            line += f" · consistent (>=3 lands, typical n={n_typ}) {cons}"
        else:
            line += f" · consistency N/A (typical n={n_typ}; the ruler only exists at n=5 - COVERAGE cell)"
        print(f"\n  == {cell}" + (f"   [PANEL reading: the first {first_n} runs per query]" if first_n else ""))
        print(line)
        if timeouts:
            print(f"     + {sum(timeouts.values())} pipeline timeouts (NOT runs; --resume ignores them)"
                  f" across {dict(timeouts)}")
        print(f"     outcomes: {dict(oc.most_common())}")
        _mf = [x for v in real.values() for x in v if x["outcome"] == "mechanics_failed"]
        if _mf:
            _c = Counter(mechanics_cause(x.get("errors")) for x in _mf)
            _to = _c.get("execution timeout", 0)
            print(f"     ├─ mechanics_failed by CAUSE: {dict(_c.most_common())}")
            if _to:
                _pct = 100 * _to / len(_mf)
                print(f"     └─ {_to} of {len(_mf)} ({_pct:.0f}%) are EXECUTION TIMEOUT — VALID SQL that")
                print(f"           doesn't finish within budget. NOT a writing failure; do not sum as one.")
        for q in sorted(real):
            L = sum(1 for x in real[q] if x["outcome"] == "rewrite_correct")
            extra = f" (+{timeouts[q]} to)" if timeouts.get(q) else ""
            print(f"       {q:>5}: {len(real[q])} runs{extra} · {L} lands")


if __name__ == "__main__":
    main()
