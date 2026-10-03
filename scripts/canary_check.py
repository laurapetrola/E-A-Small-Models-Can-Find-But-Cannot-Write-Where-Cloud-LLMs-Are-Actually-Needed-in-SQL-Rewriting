#!/usr/bin/env python3
"""CANARY — validate the first saved run of a cell before letting it spend the rest.

Reads the earliest real record in a store and checks that it matches the intended configuration
(writer, rules, plan, masking, index-validation mode), so a misconfigured cell is caught after one
run instead of after it completes. It checks the RECORD (what the server actually applied), not the
.env (what was requested) — that distinction is the whole point.

Usage:
  python scripts/canary_check.py <store> --writer cloud:deepseek-v4-flash --rules off \
      --plan on --index executed [--find qwen-reasoning] [--masking on]

Exit 0 = the cell is configured as intended. Exit 1 = stop, do not spend.
"""
import argparse
import glob
import json
import sys


def load_first(store):
    """Returns the earliest record that actually exercised the pipeline (a baseline timeout is not a run)."""
    recs = []
    for p in glob.glob(f".cache/suggestions_{store}/*.json"):
        try:
            r = json.load(open(p))
        except Exception:
            continue
        if r.get("outcome") == "timeout" and not r.get("writer"):
            continue
        recs.append(r)
    return sorted(recs, key=lambda r: r.get("timestamp", ""))[0] if recs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("store")
    ap.add_argument("--writer")
    ap.add_argument("--find")
    ap.add_argument("--rules", choices=["on", "off"])
    ap.add_argument("--plan", choices=["on", "off"])
    ap.add_argument("--masking", choices=["on", "off"])
    ap.add_argument("--index", choices=["executed", "simulated"])
    ap.add_argument("--single-agent", action="store_true",
                    help="cell 0d: assert the record carries no FIND strategy (the cloud model works "
                         "alone, the LITHE-shaped monolithic baseline)")
    a = ap.parse_args()

    r = load_first(a.store)
    if r is None:
        print(f"CANARY: no run recorded yet in {a.store} — nothing to check")
        return 0

    fails = []
    model = str(r.get("model") or "")
    writer = str(r.get("writer") or "")

    if a.writer and writer != a.writer:
        fails.append(f"writer is {writer!r}, expected {a.writer!r}")
    if a.find and a.find not in model:
        fails.append(f"model label {model!r} does not contain {a.find!r}")

    if a.single_agent:
        strat = (r.get("strategy") or "").strip()
        if strat:
            fails.append(f"single-agent control STILL received a FIND strategy: {strat[:70]!r}")

    if a.rules:
        applied = bool(r.get("apply_mode"))
        in_prompt = list(r.get("rules_in_prompt") or [])
        if a.rules == "on" and not (applied and in_prompt):
            fails.append(f"rules should be ON: apply_mode={applied} rules_in_prompt={in_prompt}")
        if a.rules == "off" and (applied or in_prompt):
            fails.append(f"rules should be OFF: apply_mode={applied} rules_in_prompt={in_prompt}")

    if a.plan == "off" and "noplan" not in model:
        fails.append(f"plan should be OFF but label has no 'noplan': {model!r}")
    if a.plan == "on" and "noplan" in model:
        fails.append(f"plan should be ON but label says 'noplan': {model!r}")
    if a.masking == "on" and "schemalink" not in model:
        fails.append(f"masking+schema-linking expected but label lacks 'schemalink': {model!r}")

    if a.index:
        idx = _index_validation(a.store)
        if a.index == "executed" and idx == "absent":
            print(f"CANARY: no index record yet in {a.store} — the index axis is an escalation path and "
                  f"the canary run landed cleanly; this is not an error. Index not verified in this check.")
        elif a.index == "executed" and idx != "executed":
            fails.append(f"index validation is {idx!r}, expected 'executed' "
                         f"(the recommendation would rest on a cost ESTIMATE)")

    m = r.get("metrics") or {}
    if writer.startswith("cloud:") and not (m.get("writer_tokens_out") or 0):
        fails.append("writer_tokens_out is 0 — cost instrumentation is not reaching the store")

    if fails:
        print(f"CANARY FAILED for {a.store} — STOP, do not spend the cell:")
        for f in fails:
            print(f"   ✗ {f}")
        return 1
    print(f"CANARY OK for {a.store}: writer={writer} · model={model} · "
          f"rules={'on' if r.get('apply_mode') else 'off'} · tokens_out={m.get('writer_tokens_out')}")
    return 0


def _index_validation(store):
    """Can this cell validate an index by execution at all? A capability check, not a per-record draw:
    passes if ANY recommendation in the store achieved 'executed' validation, since a single successful
    measurement already demonstrates the capability (a record that is merely 'estimated' does not)."""
    vistos = set()
    for p in glob.glob(f".cache/index_{store.replace('suggestions_', '')}/*.json"):
        try:
            r = json.load(open(p))
        except Exception:
            continue
        for rec in (r.get("recommendations") or []):
            if "validation" in rec:
                vistos.add(rec["validation"])
    if not vistos:
        return "absent"
    return "executed" if "executed" in vistos else sorted(vistos)[0]


if __name__ == "__main__":
    sys.exit(main())
