#!/usr/bin/env python3
"""Standalone feasibility probe for the corrector (RQ5): does the LOCAL coder
(qwen2.5-coder:7b) fix class-b records already in the suggestion store? If a repair
PRESERVES the strategy and passes S=1, then b->a means the original FIND was VALID
(the bottleneck was WRITE, not FIND).

Does not touch the graph or the server — talks directly to Ollama (coder) and the DB (S=1).
Reuses backend.build_corrector_prompt / extract_query / corrector_preserved_strategy /
sample_hash, and corrector._coder_llm.

Run with the same .env as the server (CORRECTOR_MODEL, DB_URI):
    python scripts/test_corrector_feasibility.py
    python scripts/test_corrector_feasibility.py --only q38 q9
    python scripts/test_corrector_feasibility.py --model qwen-reasoning+think --limit 5
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv()

from langchain_core.messages import HumanMessage
from src.connections import get_llm
from src.pipeline.backends import get_backend, get_db_type
from src.pipeline.nodes.corrector import _coder_llm, _norm, _writer_which, writer_label
from src.pipeline.nodes.executor import _robust_explain_analyze

_CLASS_B = ("mechanics_failed", "equivalence_failed_semantic", "equivalence_failed_structural")


def _err_kind(msg: str) -> str:
    """Classifies an engine error; only a DIALECT (PG-ism) error warrants a backend-specific coder."""
    m = (msg or "").lower()
    if not m:
        return "no hash"
    if any(k in m for k in ("3024", "maximum statement", "statement timeout", "canceling statement", "interrupted")):
        return "TIMEOUT (slow, NOT-dialect)"
    if any(k in m for k in ("1054", "unknown column", "does not exist", "undefined")):
        return "SCOPE/column (NOT-dialect)"
    if any(k in m for k in ("1235", "not supported", "full outer join", "no support")):
        return "⚠️ DIALECT (feature) → PG-ism → specialize coder"
    if any(k in m for k in ("1064", "syntax error", "near '")):
        return "⚠️ DIALECT? (syntax) → may be PG-ism"
    if any(k in m for k in ("1146", "table") ) and "exist" in m:
        return "table does not exist"
    return "other"


_EQUIV_GARANTIDA = ("decorrel", "window", "pre-filter", "prefilter", "pré-filtro", "pre filter",
                    "reorder", "reordenar", "comma", "explicit join", "explicit inner", "inner join",
                    "pushdown", "push filter", "push the filter", "materializ")
_CONDICIONAL = ("in subquery", "in→", "in to", "semi-join", "semi join", "intersect", "except",
                "union", "or→", "or to union", "exists", "distinct")


def _technique_prior(suggestions) -> str:
    """Prior used to disambiguate a b_nonequiv; CONDICIONAL takes priority (source of equivalence risk)."""
    s = " ".join(suggestions or []).lower()
    if not s:
        return "unlabeled technique → reconstruct by hand"
    if any(k in s for k in _CONDICIONAL):
        return "FIND-invalid LIKELY (CONDITIONAL technique — needs dedup/count; confirm by reconstruction)"
    if any(k in s for k in _EQUIV_GARANTIDA):
        return "WRITE-hard LIKELY (equivalence-GUARANTEED technique → an equivalent exists)"
    return "unclassified technique → reconstruct by hand"


def _qname(raw: str) -> str:
    import hashlib
    h = hashlib.sha256(raw.encode()).hexdigest()[:12]
    for qf in glob.glob("queries/**/*.json", recursive=True):
        try:
            q = json.load(open(qf))
        except Exception:
            continue
        sql = q.get("sql") or q.get("query") or ""
        if sql and hashlib.sha256(sql.encode()).hexdigest()[:12] == h:
            return qf.split("/")[-1].replace(".json", "")
    return h[:8]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen-reasoning", help="EXACT label (e.g. qwen-reasoning [bare/on-default], qwen-reasoning+think, qwen-reasoning+nothink)")
    ap.add_argument("--engine", default=os.getenv("DB_TYPE", "postgres"))
    ap.add_argument("--only", nargs="*", help="query names (q38 q9 ...)")
    ap.add_argument("--limit", type=int, default=0, help="max number of cases (0 = all)")
    ap.add_argument("--no-gain", action="store_true", help="only S=1 (skip timing measurement — faster)")
    ap.add_argument("--md", nargs="?", const="AUTO", default=None,
                    help="save result as markdown; no path -> experiments/{model}/{engine}/repair_probe.md")
    ap.add_argument("--generate", action="store_true",
                    help="GENERATE-from-strategy: FIND-agent describes the strategy in words -> coder "
                         "WRITES from scratch (does not patch the botch). Measures the FIND/WRITE split.")
    ap.add_argument("--audit", default=None,
                    help="DIAGNOSTIC: saves the (botch, repair) pairs that reached S=1 to a JSONL, "
                         "with the STRUCTURAL verdict (technique_preserved) alongside the Jaccard — to measure "
                         "how many S=1 repairs did NOT preserve the technique (gate audit).")
    args = ap.parse_args()

    backend = get_backend()
    env_engine = get_db_type()
    if args.engine != env_engine:
        sys.exit(f"❌ --engine {args.engine} but .env points DB_TYPE={env_engine}. "
                 f"The {args.engine} records would be verified against the {env_engine} DB (wrong). "
                 f"Switch .env to {args.engine} (DB_URI + VERIFY_DB_URI) before running.")
    _which = _writer_which()
    coder = _coder_llm(_which)
    print(f"coder = {writer_label(_which)} "
          f"(LOCAL={'yes' if _which == 'local' else '⚠️ CLOUD!'}) | engine={args.engine}\n")

    seen, cases = set(), []
    for f in sorted(glob.glob(os.path.join(os.getenv("SUGGESTION_STORE_DIR", ".cache/suggestions"), "*.json")), reverse=True):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if (d.get("model", "") or "") != args.model:
            continue
        if (d.get("db_type") or "") != args.engine:
            continue
        if not (args.generate and d.get("strategy")) and d.get("outcome") not in _CLASS_B:
            continue
        broken = (d.get("reached_sql") or d.get("optimized_sql") or "").strip()
        raw = (d.get("raw_sql") or "").strip()
        if not broken or not raw:
            continue
        qn = _qname(raw)
        if args.only and qn not in args.only:
            continue
        key = (qn, _norm(broken))
        if key in seen:
            continue
        seen.add(key)
        cases.append((qn, raw, broken, d.get("errors") or [], d.get("outcome"), d.get("suggestions") or [], d.get("strategy")))
    if args.limit:
        cases = cases[:args.limit]

    nq = len(set(c[0] for c in cases))
    print(f"distinct botches to test: {len(cases)} (from {nq} queries) — {[c[0] for c in cases]}\n")
    from collections import Counter
    buckets = Counter()
    rows = []
    audit = []
    budget = int(os.getenv("EXPLAIN_ANALYZE_TIMEOUT_S", "120"))
    vb = int(os.getenv("VERIFY_SAMPLE_HASH_TIMEOUT_S", "60"))
    max_iters = int(os.getenv("CORRECTOR_REFLECT_ITERS", "2"))
    rich_fb = os.getenv("RICH_EQUIVALENCE_FEEDBACK") == "1"
    cot_coder = os.getenv("COT_CODER") == "1"
    if rich_fb:
        print("→ RICH_EQUIVALENCE_FEEDBACK ON (count/shape diff on S≠1)")
    if cot_coder:
        print("→ COT_CODER ON (coder reasons in words before writing the SQL)")
    if rich_fb or cot_coder:
        print()

    find_llm = None
    if args.generate:
        print("→ GENERATE-from-strategy ON (persisted strategy → replay; otherwise derived from the rewrite)\n")

    def _strip_think(t: str) -> str:
        import re as _re
        return _re.sub(r"<think>.*?</think>", " ", t or "", flags=_re.DOTALL | _re.IGNORECASE).strip()

    schema_ctx_map = {}
    if os.getenv("SCHEMA_LINKING") == "1" and not args.generate:
        import numpy as _np, faiss as _faiss
        from langchain_ollama import OllamaEmbeddings
        cat = backend.schema_catalog()
        col_docs = [(t, f"{t}.{c} {ty}") for t, cols in cat.items() for c, ty in cols]
        emb = OllamaEmbeddings(model=os.getenv("EMBED_MODEL", "nomic-embed-text"))
        mat = _np.array(emb.embed_documents([d[1] for d in col_docs]), dtype="float32")
        _faiss.normalize_L2(mat); _idx = _faiss.IndexFlatIP(mat.shape[1]); _idx.add(mat)
        topk = int(os.getenv("SCHEMA_LINK_TOPK", "40"))
        def _schema_block(raw_sql):
            qv = _np.array([emb.embed_query(raw_sql)], dtype="float32"); _faiss.normalize_L2(qv)
            _, ii = _idx.search(qv, min(topk, len(col_docs)))
            tables = {col_docs[i][0] for i in ii[0]} | set(backend._base_tables(raw_sql) or [])
            lines = [f"- {t}(" + ", ".join(c for c, _ in cat[t]) + ")" for t in sorted(tables) if t in cat]
            return "AVAILABLE COLUMNS (these exist — use ONLY these, never invent a column):\n" + "\n".join(lines) + "\n\n"
        for _raw in {c[1] for c in cases}:
            schema_ctx_map[_raw] = _schema_block(_raw)
        print(f"→ schema-linking ON: {len(col_docs)} indexed columns (nomic-embed-text+faiss); blocks for {len(schema_ctx_map)} queries\n")

    ref_cache = {}
    ref_rows_cache = {}

    def _reference(raw):
        """Equivalence reference for the original query, computed once per query (hot) and reused across botches."""
        if raw in ref_cache:
            return ref_cache[raw]
        oh, oerr = backend.sample_hash(raw)
        timed_out = bool(oerr) and backend.is_timeout_error(oerr)
        res = (oh, None, "full", timed_out, _err_kind(oerr))
        if not oh and oerr and os.getenv("VERIFY_DB_URI"):
            vuri, oh2, oerr2 = os.getenv("VERIFY_DB_URI"), None, None
            for attempt in range(2):
                oh2, oerr2 = backend.sample_hash(raw, timeout_s=vb, uri=vuri)
                if oh2:
                    break
                if attempt == 0:
                    print(f"   [warming up SF1… 1st pass timed out: {_err_kind(oerr2)}]")
            if oh2:
                res = (oh2, vuri, "SF1", timed_out, _err_kind(oerr))
            else:
                print(f"   [original UNVERIFIABLE] full[{_err_kind(oerr)}] SF1[{_err_kind(oerr2)}]")
                res = (None, None, "full", timed_out, _err_kind(oerr))
        ref_cache[raw] = res
        return res

    for qn, raw, broken, errors, outcome, suggs, persisted_strategy in cases:
        print(f"── {qn} ({outcome}) ──")
        cls, detail = "b_revert", ""
        ref_hash, ref_uri, verified_on, orig_timed_out, ref_why = _reference(raw)
        if not ref_hash:
            cls, detail = "b_unverif", f"original unverifiable ({ref_why})"
            print("   → b→b (original unverifiable — equivalence can't even be checked)")
        else:
            broken_now, errs_now, history, repaired, s1 = broken, errors, [], None, False
            strategy = None
            if args.generate:
                if persisted_strategy:
                    strategy = persisted_strategy
                    print(f"   [PERSISTED strategy] {strategy[:100]}…")
                else:
                    try:
                        if find_llm is None:
                            _fam = args.model.split("+")[0]
                            _rsn = True if "+think" in args.model else (False if "+nothink" in args.model else None)
                            find_llm = get_llm(family=_fam, reasoning=_rsn)
                        strategy = _strip_think(find_llm.invoke([HumanMessage(content=backend.build_strategy_prompt(raw, broken))]).content)
                        print(f"   [derived strategy] {strategy[:100]}…")
                    except Exception as e:
                        strategy = ""; print(f"   [strategy] failed: {e}")
            for k in range(1, max_iters + 1):
                try:
                    if args.generate:
                        _gschema = backend.relevant_schema_block(raw) if os.getenv("SCHEMA_LINKING", "").strip().lower() in ("1", "true", "on", "yes") else ""
                        prompt = backend.build_generate_prompt(original=raw, strategy=strategy, errors=errs_now,
                                                               history="\n\n".join(history[-2:]), cot=cot_coder, schema_context=_gschema)
                    else:
                        prompt = backend.build_corrector_prompt(original=raw, broken=broken_now, errors=errs_now,
                                                                history="\n\n".join(history[-2:]), cot=cot_coder,
                                                                schema_context=schema_ctx_map.get(raw, ""))
                    cand = backend.extract_query(coder.invoke([HumanMessage(content=prompt)]).content)
                except Exception as e:
                    cls, detail = "b_revert", f"coder error: {e}"; break
                if not cand or _norm(cand) in (_norm(broken), _norm(raw)) or (history and _norm(cand) == _norm(history[-1])):
                    cls, detail = "b_revert", f"no-op/revert (iter {k})"
                    if k == 1: print("   ❌ no-op/revert (coder could not repair it)")
                    break
                if args.generate:
                    import difflib as _dl
                    if _dl.SequenceMatcher(None, _norm(cand), _norm(raw)).ratio() > 0.95:
                        errs_now = ["You practically REPRODUCED the original — APPLY the strategy, don't return the original."]
                        history.append(cand); broken_now = cand; cls, detail = "b_revert", f"≈original (iter {k})"; continue
                    if os.getenv("WRITER_LINT", "").strip().lower() in ("1", "true", "on", "yes"):
                        _lok, _lmsg = backend.lint_self_consistency(cand)
                        if not _lok:
                            print(f"   [iter {k}] lint reject: {_lmsg[:70]}")
                            errs_now = [f"SELF-CONSISTENCY error in your previous rewrite — you MUST fix it: {_lmsg}"]
                            history.append(cand); broken_now = cand; cls, detail = "b_lint", f"lint reject (iter {k})"; continue
                else:
                    tp_ok, tp_why = backend.technique_preserved(broken, cand, original=raw)
                    if not backend.corrector_preserved_strategy(raw, broken, cand) or tp_ok is False:
                        why = tp_why if tp_ok is False else "changed strategy (low Jaccard)"
                        if os.getenv("DUMP_REJECTED"):
                            with open(os.getenv("DUMP_REJECTED"), "a") as _fh:
                                _fh.write(json.dumps({"query": qn, "iter": k, "why": why, "broken": broken, "cand": cand, "original": raw}, ensure_ascii=False) + "\n")
                        errs_now = ["You CHANGED the strategy or REVERTED to the original — keep the broken rewrite's TECHNIQUE, "
                                    "fix ONLY the SQL mechanics. Do NOT go back to the original query or switch transformation."]
                        history.append(cand); broken_now = cand; cls, detail = "b_revert", f"{why} (iter {k})"; continue
                rh, rerr = backend.sample_hash(cand, timeout_s=(vb if ref_uri else None), uri=ref_uri)
                if rerr:
                    k_kind = _err_kind(rerr)
                    print(f"   [iter {k}] repair failed [{k_kind}]: {rerr[:60]}")
                    errs_now = [rerr]; history.append(cand); broken_now = cand
                    cls, detail = ("b_dialeto" if "DIALECT" in k_kind else "b_exec"), f"{k_kind} (iter {k})"; continue
                if rh == ref_hash:
                    repaired, s1 = cand, True; print(f"   ✓ equivalent (iter {k}, via {verified_on})"); break
                print(f"   [iter {k}] S≠1 (different rows)")
                rich_msg = None
                if rich_fb:
                    rk = (raw, ref_uri)
                    if rk not in ref_rows_cache:
                        ref_rows_cache[rk], _ = backend.sample_rows(raw, n=100, timeout_s=(vb if ref_uri else None), uri=ref_uri)
                    cand_rows, _ = backend.sample_rows(cand, n=100, timeout_s=(vb if ref_uri else None), uri=ref_uri)
                    rich_msg = backend.equivalence_diff(ref_rows_cache[rk], cand_rows)
                    if rich_msg: print(f"      ↳ rich-fb: {rich_msg[:90]}…")
                errs_now = [rich_msg] if rich_msg else \
                    ["Your rewrite returns DIFFERENT ROWS from the original (S≠1). Preserve EXACTLY the same result-set."]
                history.append(cand); broken_now = cand; repaired = cand; cls, detail = "b_nonequiv", f"persistent S≠1 ({k} attempts)"
            if s1:
                if args.audit is not None:
                    sok, sreason = backend.technique_preserved(broken, repaired, original=raw)
                    audit.append({"query": qn, "outcome": outcome, "struct_ok": sok, "struct_reason": sreason,
                                  "broken": broken, "repaired": repaired, "original": raw})
                    tag = {True: "✓ technique preserved", False: "✗ TECHNIQUE CHANGED", None: "? not parseable"}[sok]
                    print(f"   [audit] structural: {tag} — {sreason}")
                if args.no_gain:
                    cls, detail = "nogain", f"S=1 ({verified_on}); gain not measured"; print("   → b→a? (no gain)")
                elif orig_timed_out:
                    rh_full, rerr_full = backend.sample_hash(repaired)
                    if rh_full and not rerr_full:
                        cls, detail = "a", f"orig times out on full; repair COMPLETES on full (equiv {verified_on}) → gain≥floor"
                        print("   → ✅ b→a (repair runs on full where the original times out)")
                    else:
                        cls, detail = "cand", f"equiv on {verified_on}; orig AND repair time out on full ({_err_kind(rerr_full)})"
                        print(f"   → ⏱ b→a CANDIDATE (engine: repair equals on SF1 but times out on full [{_err_kind(rerr_full)}])")
                else:
                    try:
                        om = _robust_explain_analyze(backend, raw, timeout_s=budget).get("execution_time_ms")
                        rm = _robust_explain_analyze(backend, repaired, timeout_s=budget).get("execution_time_ms")
                    except Exception as e:
                        om = rm = None; cls, detail = "nogain", f"measurement error: {e}"
                    if cls == "nogain": print(f"   → gain: {detail}")
                    elif om is None: cls, detail = "a", "orig timeout on ANALYZE → gain≥floor"; print("   → ✅ b→a")
                    elif rm is None: cls, detail = "b_unverif", "repaired version timed out"; print("   → b→b (repaired timeout)")
                    else:
                        gain = (om - rm) / om * 100 if om else 0.0
                        detail = f"{om:.0f}ms→{rm:.0f}ms ({gain:+.1f}%)"; print(f"   gain: {detail}")
                        land = float(os.getenv("GAIN_LAND_PCT", "5"))
                        if gain > land: cls = "a"; print(f"   → ✅ b→a (LANDED, {gain:+.1f}% > {land:.0f}%)")
                        elif gain < -land: cls = "reg"; print(f"   → ⚠️ b→reg ({gain:+.1f}% < -{land:.0f}%) — technique counterproductive on this plan (FIND-quality)")
                        else: cls = "d"; print(f"   → b→d (no-op, {gain:+.1f}% within ±{land:.0f}% = noise)")
            else:
                tip = {"b_nonequiv": "persistent S≠1 → ADJUDICATE",
                       "b_exec": "execution error (scope/mechanics) — coder could not write a valid rewrite",
                       "b_dialeto": "⚠️ DIALECT/PG-ism → specialize coder per backend",
                       "b_revert": "coder reverted/no-op — could not repair it"}.get(cls, "")
                if cls == "b_nonequiv":
                    prior = _technique_prior(suggs)
                    detail = f"{detail} → {prior}"
                    tip = f"persistent S≠1 → {prior}"
                    cls = "b_find" if "FIND-invalid" in prior else "b_wnoneq"
                print(f"   → 🚨 b→b [{cls}]: {tip}")
        print()
        buckets[cls] += 1
        rows.append((qn, outcome, cls, detail))

    n = len(cases)
    land = float(os.getenv("GAIN_LAND_PCT", "5"))
    bt = buckets['b_find'] + buckets['b_wnoneq'] + buckets['b_exec'] + buckets['b_dialeto'] + buckets['b_revert'] + buckets['b_unverif']
    find_valido   = buckets['a']
    find_nulo     = buckets['d'] + buckets['reg'] + buckets['reg_marg']
    write_fix_pend = buckets['cand'] + buckets['nogain']
    write_duro    = buckets['b_exec'] + buckets['b_dialeto'] + buckets['b_revert'] + buckets['b_wnoneq']
    find_invalido = buckets['b_find']
    inverif       = buckets['b_unverif']
    answerable    = n - inverif
    pct = lambda x, d: f"{100*x/d:.0f}%" if d else "—"
    verdict = [
        f"VERDICT — FIND or WRITE? ({args.model} / {args.engine}, {n} botches from {nq} queries)",
        f"  ✅ FIND VALID (S=1 + gain > {land:.0f}% = landed) : {find_valido}/{n} ({pct(find_valido,n)})   → real FIND, bottleneck was WRITE",
        f"  ∅  FIND NULL/BAD (S=1, |gain| ≤ {land:.0f}% or worse) : {find_nulo}/{n}   → WRITE-fixable but FIND cosmetic/noise (d/reg)",
        f"  ⏳ WRITE-fixable, FIND PENDING (no gain) : {write_fix_pend}/{n}   → reached S=1; gain measurement MISSING to separate a from d (stage 2)",
        f"  🔧 WRITE-hard (coder did not write a valid rewrite) : {write_duro}/{n} ({pct(write_duro,n)})   [exec {buckets['b_exec']} · revert {buckets['b_revert']} · dialect {buckets['b_dialeto']} · S≠1-equiv-guaranteed {buckets['b_wnoneq']}]",
        f"  ❌ FIND INVALID (no equivalent) ........ : {find_invalido}/{n}   [b_nonequiv conditional, prior]",
        f"  ·  unverifiable (orig timeout) ........... : {inverif}/{n}",
        f"  ➜ FIND is rarely the bottleneck: only {find_invalido}/{answerable} invalid. The rest is WRITE — but {write_fix_pend} are PENDING gain measurement (stage 2) to separate a (WRITE) from d (FIND∅).",
    ]
    summary = [
        f"DETAIL ({n} distinct botches, from {nq} queries) — repair with REFLECTION (≤{max_iters} coder attempts):",
        f"  ✅ b→a    (S=1 + gain > {land:.0f}% = LANDED)   : {buckets['a']}/{n}  ← real FIND (bottleneck = WRITE)",
        f"  ∅  b→d    (S=1, |gain| ≤ {land:.0f}% = no-op)   : {buckets['d']}/{n}  ← cosmetic FIND / within noise",
        f"  ⚠️ b→reg  (S=1, regresses < -{land:.0f}%)          : {buckets['reg']}/{n}",
        f"  ⏳ S=1 reached, gain NOT measured        : {buckets['cand']+buckets['nogain']}/{n}  ← PENDING (cand {buckets['cand']} + nogain {buckets['nogain']})",
        f"  🚨 b→b    (not rescued)                  : {bt}/{n}, by TYPE:",
        f"        · FIND-invalid (conditional prior): {buckets['b_find']}",
        f"        · WRITE-hard: S≠1 w/ guaranteed equiv: {buckets['b_wnoneq']}",
        f"        · WRITE-hard: exec/scope error     : {buckets['b_exec']}",
        f"        · WRITE-hard: DIALECT/PG-ism       : {buckets['b_dialeto']}",
        f"        · WRITE-hard: revert/no-op         : {buckets['b_revert']}",
        f"        · unverifiable (orig timeout)      : {buckets['b_unverif']}",
    ]
    print("=" * 60)
    for ln in verdict:
        print(ln)
    print("-" * 60)
    for ln in summary:
        print(ln)
    print("  → the b→b 'persistent S≠1' is the residue to ADJUDICATE (FIND-invalid vs WRITE-hard: technique-prior + reconstruction).")

    if args.md:
        if args.md != "AUTO":
            path = args.md
        else:
            _fam = {"qwen-reasoning": "qwen/reasoning off",
                    "qwen-reasoning+nothink": "qwen/reasoning off",
                    "qwen-reasoning+think": "qwen/reasoning on",
                    }.get(args.model, args.model.replace("+", "_").replace("/", "_"))
            path = f"documentation/experiments/raw/{_fam}/{args.engine}/repair_probe.md"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        coder_name = os.getenv("CORRECTOR_MODEL") or os.getenv("FORMALIZER_MODEL", "qwen2.5-coder:7b")
        md = [f"# Repair-probe — {args.model} / {args.engine}",
              f"> coder={coder_name} (LOCAL), reflection ≤{max_iters} · hot reference reused per query · `scripts/test_corrector_feasibility.py`.",
              "> b→{a,d,reg,b}: does the local coder fix the WRITE of the class-b records? (preserves-strategy + S=1 + gain). b→b by subtype.",
              "", "## " + verdict[0], ""] + [v.strip() for v in verdict[1:]] + [
              "", "## By botch", "", "| query | orig outcome | post-repair | detail |", "|---|---|---|---|"]
        _lab = {"a": "✅ b→a (landed)", "d": "∅ b→d (no-op)", "reg": "⚠️ b→reg (regresses a lot)", "reg_marg": "? b→reg marginal",
                "nogain": "⏳ S=1, gain pending", "cand": "⏳ S=1 (SF1), gain pending (full times out)",
                "b_find": "❌ b→b FIND-invalid (conditional)", "b_wnoneq": "🔧 b→b WRITE-hard (S≠1, guaranteed equiv)",
                "b_exec": "🔧 b→b WRITE-hard (exec/scope error)", "b_dialeto": "🔧 b→b WRITE-hard (DIALECT/PG-ism)",
                "b_revert": "🔧 b→b WRITE-hard (revert/no-op)", "b_unverif": "· b→b unverifiable"}
        for qn, outcome, cls, detail in rows:
            md.append(f"| {qn} | {outcome} | {_lab.get(cls, cls)} | {detail} |")
        md += ["", "## " + summary[0], ""] + [s.strip() for s in summary[1:]]
        open(path, "w").write("\n".join(md) + "\n")
        print(f"\n📝 saved to {path}")

    if args.audit is not None:
        os.makedirs(os.path.dirname(args.audit) or ".", exist_ok=True)
        with open(args.audit, "w") as fh:
            for rec in audit:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        nS1 = len(audit)
        bad = [r for r in audit if r["struct_ok"] is False]
        unp = [r for r in audit if r["struct_ok"] is None]
        ok = nS1 - len(bad) - len(unp)
        print("\n" + "=" * 60)
        print(f"[STRUCTURAL AUDIT] {nS1} S=1 repairs (passed the Jaccard gate):")
        print(f"  ✓ technique preserved (AST) : {ok}/{nS1}")
        print(f"  ✗ TECHNIQUE CHANGED        : {len(bad)}/{nS1}  ← Jaccard passed BUT structure fails (re-optimization)")
        print(f"  ? not parseable (fallback) : {unp}/{nS1}" if False else f"  ? not parseable (fallback) : {len(unp)}/{nS1}")
        if bad:
            print("  divergences (query — reason):")
            for r in bad:
                print(f"    · {r['query']}: {r['struct_reason']}")
        print(f"  → if ✗ is HIGH, the Jaccard gate was too loose (let re-optimization through) → redo with a structural gate.")
        print(f"📝 pairs saved to {args.audit} (manual inspection)")


if __name__ == "__main__":
    main()
