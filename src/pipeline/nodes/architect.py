import os
import time
from langchain_core.messages import HumanMessage, SystemMessage
from src.connections import get_llm
from src.pipeline.backends import get_backend
from src.pipeline.cache.semantic_cache import SemanticCache
from src.pipeline.state import PipelineState

# Error-based reflection cap. N reflections = N+1 total attempts (T1 + N retries on rejection).
# Default 2 (= 3 attempts). Configurable so the count can be A/B-tested without code edits — MUST
# stay uniform across all models in a comparison (it is a system parameter, not a per-model tune).
MAX_REFLECTION_ITERATIONS = int(os.getenv("REFLECTION_ITERATIONS", "2"))


def _hw_pin() -> dict:
    """HW_PIN: fix the hardware hints to DETERMINISTIC values for the HW_HINTS-as-lever ablation, instead
    of reading the LIVE (volatile) values from the DB. The live `cache_hit_ratio_pct` drifts every run
    (cumulative pg_stat_database) → the prompt was non-reproducible. Pinning holds the HW block constant so
    the FIND is a pure function of the HW SIGNAL, letting us test whether the model reads it SEMANTICALLY
    (expensive I/O → decorrelate) or just gets perturbed. Format (any subset, comma-separated):
      HW_PIN=cache=20,rpc=8.0,spc=1.0,wm=4   → cache_hit_ratio_pct/random_page_cost/seq_page_cost/work_mem_mb
    Empty/unset → {} (caller falls back to live hardware_hints()). Same dict shape build_fallback_prompt reads."""
    raw = os.getenv("HW_PIN", "").strip()
    if not raw:
        return {}
    keymap = {"cache": "cache_hit_ratio_pct", "rpc": "random_page_cost",
              "spc": "seq_page_cost", "wm": "work_mem_mb"}
    pin: dict = {}
    for tok in raw.split(","):
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        k = keymap.get(k.strip().lower())
        if k:
            try:
                pin[k] = float(v.strip())
            except ValueError:
                pass
    return pin


_STRATEGY_TRIGGERS = ("two_agent_strategy", "cached_strategy", "fixed_strategy")


def _strategy_counters(state: dict, trigger: str | None) -> dict:
    """Loop 2 (2-agent) counters after one architect pass.

    BUG FIXED 06/12 (Step 3B, SQLStorm): the count was `+1 if strategy_out is not None and …`.
       When the FIND blew past `ARCHITECT_TIMEOUT_S` (450 s), `strategy_out` stayed None ⇒ the attempt did NOT
       count, but `corrector_attempts` went back to 0 ⇒ the corrector repairs the previous SQL → no_gain → back to the
       architect → blows up again → … WITHOUT LIMIT. `ss_25074 run1` spun for ~11 h (36 repairs, 38
       qwen calls) until the server was stopped. Now one FIND pass counts as 1 of the
       `MAX_STRATEGY_ATTEMPTS` whether or not it produced a strategy: blowing the deadline IS spending an attempt.
       C1/P1 ran with the old behavior (the affected runs will have ended in a socket timeout).
    """
    is_new = trigger in _STRATEGY_TRIGGERS
    return {
        "strategy_attempts": state.get("strategy_attempts", 0) + (1 if is_new else 0),
        "corrector_attempts": 0 if is_new else state.get("corrector_attempts", 0),
    }


def _invoke_with_deadline(llm, messages):
    """Invoke the LLM, capping a SINGLE call's wall-clock at ARCHITECT_TIMEOUT_S (0 = no cap).
    On the cap, stop streaming and return whatever was generated so far + timed_out=True — so a runaway
    thought is CAPTURED (we see WHERE it got stuck) instead of hanging until the HTTP client gives up.
    This bounds ONE thought, not the whole run (reflection still gets its own attempts).

    Also captures the model's THINKING (chain-of-thought) when reasoning is ON: Ollama returns it in a
    SEPARATE field (`additional_kwargs['reasoning_content']`), NOT inline in content — so without grabbing
    it here the reasoning trace was being LOST (it never reached the suggestion store). Returns
    (content, thinking, timed_out); thinking is "" when reasoning is off."""
    deadline_s = float(os.getenv("ARCHITECT_TIMEOUT_S", "0") or 0)
    if deadline_s <= 0:
        r = llm.invoke(messages)
        return (r.content or ""), ((r.additional_kwargs or {}).get("reasoning_content") or ""), False
    echo = os.getenv("ARCHITECT_ECHO", "").strip().lower() in ("1", "true", "on", "yes")
    t0 = time.perf_counter()
    parts, think_parts, timed_out = [], [], False
    for chunk in llm.stream(messages):
        piece = getattr(chunk, "content", "") or ""
        parts.append(piece)
        tk = (getattr(chunk, "additional_kwargs", {}) or {}).get("reasoning_content") or ""
        if tk:
            think_parts.append(tk)
        if echo:                              # live output to the SERVER terminal (ARCHITECT_ECHO=on)
            print(piece, end="", flush=True)
        if time.perf_counter() - t0 > deadline_s:
            timed_out = True
            break
    if echo:
        print(flush=True)
    return "".join(parts), "".join(think_parts), timed_out


def _reasoning_flag():
    """EXPLICIT thinking control for the architect — the reasoning axis is a CONTROLLED variable, not the
    engine default. `REASONING=on` → True (CoT on, captured), `off` → False (CoT off, unambiguous), unset
    → None (model/engine default — the OLD behaviour, where Ollama defaults think:false, so the reasoning
    models were NOT actually reasoning). For a defensible reasoning-vs-non-reasoning claim, set it per run:
    ON for reasoning models, OFF for non-reasoning. Same-model ON-vs-OFF (e.g. qwen3) = the cleanest test."""
    v = os.getenv("REASONING", "").strip().lower()
    if v in ("1", "true", "on", "yes"):
        return True
    if v in ("0", "false", "off", "no"):
        return False
    return None


def _discovery_mode() -> bool:
    """Discovery-phase switch. When on, every query takes the free-form (generative) path so the
    LLM proposes transforms by WRITING SQL — the substrate the Direction B->A loop learns from.
    Agnostic: "free-form" is the generative path of whatever backend is active; the decomposed
    (structured) path is the consolidated output of discovery, so it is bypassed while bootstrapping.
    """
    return os.getenv("DISCOVERY_MODE", "").strip().lower() in ("1", "true", "on", "yes")


def _find_backend() -> str:
    """FIND (architect) backend: 'local' (product — qwen via ollama) | 'cloud' (FIND CEILING — deepseek
    via API). Mirror of WRITER_BACKEND (which picks the WRITE). Cloud mode is the **CEILING**: it measures how much of
    the light model's ceiling is FIND CAPABILITY × no-opportunity — it runs the FIND on the best possible model,
    same WRITE, and compares the delta. It breaks "light/local" → it is a ceiling measurement, NEVER production."""
    return os.getenv("FIND_BACKEND", "local").strip().lower()


def _find_llm(reasoning: bool | None = None):
    """The FIND LLM. Local = get_llm (qwen; reasoning controllable by the axis). Cloud = deepseek-reasoner
    (R1, NATIVE CoT — the reasoning FIND ceiling), reusing the coder's ChatOpenAI/deepseek client. In the
    cloud, `reasoning` is inherent to the model (the ollama toggle is not passed). Model configurable via
    CLOUD_FIND_MODEL (default deepseek-reasoner)."""
    if _find_backend() == "cloud":
        from langchain_openai import ChatOpenAI
        model = os.getenv("CLOUD_FIND_MODEL") or "deepseek-reasoner"
        base = os.getenv("CLOUD_FIND_API_BASE") or os.getenv("CLOUD_CODER_API_BASE") or os.getenv("FORMALIZER_API_BASE")
        return ChatOpenAI(
            model=model, base_url=base,
            api_key=os.getenv("KEY_DEEPSEEK") or os.getenv("FORMALIZER_API_KEY") or "", temperature=0,
        )
    return get_llm(reasoning=reasoning)


def _schema_block(backend, raw_sql: str, flag: str) -> str:
    """B (schema-linking in the architect): the `relevant_schema_block` (real columns + join keys) IF `flag` is
    on; otherwise "". Gated separately to measure B-write × B-find in isolation. FAIL-OPEN (error → "", never breaks)."""
    if os.getenv(flag, "off").strip().lower() not in ("1", "true", "on", "yes"):
        return ""
    try:
        return backend.relevant_schema_block(raw_sql) or ""
    except Exception:
        return ""


def _true_failure_feedback() -> bool:
    """Minimal-reasoning-efficiency lever (`TRUE_FAILURE_FEEDBACK`, label `+truefb`): on re-strategy,
    tell the architect the REAL CLASS of the previous failure instead of collapsing everything into "could not be written"
    (bug #18). Helps the LIGHT model make better use of the attempts it has — without teaching it any technique.
    OFF by default: turning it on unconditionally would make every future run incomparable with the matrix already run."""
    return os.getenv("TRUE_FAILURE_FEEDBACK", "off").strip().lower() in ("1", "true", "on", "yes")


def _try_decomposed(raw_sql: str, backend) -> tuple[str | None, list[str], dict]:
    """Decomposed path — DETECTOR-ONLY, NO LLM. This node parses and hands the backend the components;
    the backend's `optimize_decomposed` runs its deterministic transform registry. The node knows no
    transform (no decorrelation / consolidation branch here). Returns (sql|None, suggestions,
    provenance). sql is None when no mapped transform applied -> in production the query is left
    unchanged (the LLM/free-form path is reserved for DISCOVERY)."""
    import logging
    log = logging.getLogger(__name__)

    components = backend.parse_query(raw_sql)
    if components is None:
        return None, [], {"transform": None, "trigger": "none", "suggestions": []}

    sql, prov = backend.optimize_decomposed(raw_sql, components)
    log.info(f"[decomposed] provenance: {prov}")
    return sql, prov.get("suggestions", []), prov


def architect(state: PipelineState) -> PipelineState:
    node_start = time.perf_counter()

    raw_sql = state["raw_sql"]
    reflection_errors: list[str] = state.get("reflection_errors", [])
    iterations: int = state.get("reflection_iterations", 0)
    retry_hint: str | None = state.get("retry_hint")
    retry_attempts: int = state.get("retry_attempts", 0)
    system_prompt: str = state.get("system_prompt", "You are a query optimization expert.")

    # Accumulate every non-empty rewrite attempt for the Direction B->A discovery feed. On a re-entry
    # (reflection on error, or quality retry) the PREVIOUS optimized_sql in state is the attempt that
    # was just rejected/weak — capture it before this call overwrites it. This makes attempts that
    # failed with a DB EXECUTION error (UndefinedColumn/UndefinedTable) labelable too: rejected_sql_attempts
    # only tracks STRUCTURAL rejects (for loop detection), so execution-error attempts that nonetheless
    # reached the right technique were invisible and UNDER-COUNTED cross-model convergence (the thesis signal).
    attempt_history: list[str] = list(state.get("attempt_history") or [])
    prev_attempt = (state.get("optimized_sql") or "").strip()
    if (reflection_errors or retry_hint) and prev_attempt and prev_attempt not in attempt_history:
        attempt_history.append(prev_attempt)

    # 1. Semantic cache — skip on reflection (needs rework) and on quality retry (previous result was weak).
    # DISABLE_SEMANTIC_CACHE=on forces every run COLD (the matrix needs this — otherwise runs 2/3 of the
    # same query hit the cache and skip the model, faking a 0-inference "instant" result).
    _cache_off = os.getenv("DISABLE_SEMANTIC_CACHE", "").strip().lower() in ("1", "true", "on", "yes")
    if not reflection_errors and not retry_hint and not _cache_off:
        cache = SemanticCache()
        cached = cache.lookup(raw_sql)
        if cached:
            return {**state, "optimized_sql": cached, "cache_hit": True, "status": "cache_hit"}

    # 2. Plan-Aware Interception — delegate to backend (agnostic)
    backend = get_backend()
    explain = backend.explain(raw_sql)
    # PLAN_HINTS ablation axis: off = does NOT pass the execution PLAN to the architect (measures whether the advisor is
    # really "plan-driven" or optimizes the SAME from the query STRUCTURE alone). Keeps the SCHEMA (it comes from schema_analyst,
    # another node) → level (b) "no-plan-with-schema". Withheld → the builders show "plan unavailable" and the
    # table_estimates stay empty. Default = on (current behavior). Label +noplan.
    if os.getenv("PLAN_HINTS", "on").strip().lower() in ("0", "false", "off", "no"):
        # 29/08: the message NO LONGER goes into the prompt — the builders now emit an EMPTY block
        # when `explain` carries `error`. The string below is only the internal MARKER for "plan withheld".
        # Reason: the old text went literally to the model and (a) promised a schema that, with
        # SCHEMA_LINKING=off, was not there; (b) leaked experiment vocabulary ("ablation").
        explain = {"error": "plan withheld (PLAN_HINTS=off)"}
    # HW_HINTS ablation axis: off = does NOT inject hardware into the prompt (measures whether hardware is really a lever,
    # since we are a REWRITER — the database re-optimizes and the received plan already embeds the physical config). Empty → the
    # builders skip the block (`if hw_hints:`). Default = on (keeps current behavior).
    if os.getenv("HW_HINTS", "on").strip().lower() in ("0", "false", "off", "no"):
        hw_hints = {}
    else:
        hw_hints = state.get("hw_override") or _hw_pin() or backend.hardware_hints()

    llm = _find_llm(reasoning=_reasoning_flag())   # FIND_BACKEND: local (qwen, reasoning-controllable) | cloud (CEILING = deepseek-reasoner)
    schema_context: dict = state.get("schema_context", {})

    # 3a. (HISTORICAL) Decomposed/detector path — REMOVED from the live path in the 2026-06-19 pivot.
    # The architect runs free-form on EVERY run (the `optimized_sql=None` below is hardcoded). DISCOVERY_MODE
    # NO LONGER switches the architect's path — it only gates the escalation to the index in _route_after_executor
    # (graph.py). The detector (optimize_decomposed/_reconstruct_*) remains in the backend as the
    # "deterministic WRITE" BASELINE for the PhD, but it is NOT called here (not to be confused with _try_decomposed,
    # which exists but is dead on the live path).
    table_estimates = backend.extract_table_estimates(explain)
    # ADVISOR (pivot 2026-06-19 — MEASUREMENT paper, see the paper-direction notes, §6): the LLM ALWAYS proposes
    # (free-form), reading plan + hardware + metrics; the S=1 gate validates and the DBA reviews. The
    # deterministic detector LEFT the production path — it was STATIC (shape matches → fixed rewrite) and
    # contradicted the dynamic question we measure ("the model WEIGHS the context and decides"). The
    # detector code (optimize_decomposed/_reconstruct_decorrelation/_build_consolidation) remains in the backend
    # as a "deterministic WRITE" BASELINE for study (doctorate), but is no longer called here.
    # APPLY_HEURISTICS still distinguishes unaided (raw capability) vs guided (injected hint-B).
    optimized_sql, new_suggestions = None, []
    strategy_out = state.get("strategy")   # 2-agent: the architect's strategy (None in raw mode)
    decomposed_prov = {"transform": None, "trigger": "free_form", "suggestions": []}

    # Accumulate suggestions across all attempts (deduplicated, order-preserving)
    existing_suggestions: list[str] = state.get("suggestions", [])
    for s in new_suggestions:
        if s not in existing_suggestions:
            existing_suggestions.append(s)

    # 3b. Fallback: free-form prompt if decomposed path failed or not applicable
    used_fallback = False
    architect_timed_out = False
    cached_strategy_id = None   # #12: set when the bypass reuses a cached strategy (reasoning skipped)
    rules_in_prompt = state.get("rules_in_prompt", [])
    reasoning_trace = state.get("reasoning_trace", "")
    if optimized_sql is None:
        used_fallback = True
        # PROVENANCE: record which learned rules were actually injected into THIS prompt (arch B).
        # Only the fallback path injects learned_section, so attribution is recorded only here.
        from src.pipeline.discovery.learned_rules import active_rule_names
        rules_in_prompt = active_rule_names()
        # Pass the prior attempts (the "experience" — inspired by LLM4IA): the prompt lists them so the
        # model does not loop, with the rewrite-specific nuance (retry a strategy that only botched the SQL;
        # abandon one that was valid-but-not-faster). Only on reflection/retry is attempt_history non-empty.
        from src.pipeline.nodes.corrector import two_agent_mode
        if two_agent_mode():
            # 2-AGENT: the architect DECIDES the strategy (NL-structured, NO SQL); the writer writes from it.
            # #12 BYPASS: if there is a VALIDATED strategy for THIS shape (structural match), reuse it and
            # SKIP the reasoning (efficiency path = zero reasoning). Only on the 1st pass — on re-strategy
            # (reflection/retry) the cached one already failed or we need something DIFFERENT, so reason from scratch.
            # The writer still WRITES and the executor RE-VALIDATES (S=1 + gain); the input_router hook reinforces/
            # demotes the entry by cached_strategy_id. Inert when STRATEGY_CACHE=off.
            from src.pipeline.discovery import strategy_cache
            # R2-D3 / R2-R2 (EDBT 2027 revision, #266) — UNINFORMED / GENERIC-STRATEGY WRITER control.
            # With `FIXED_STRATEGY` set, the FIND is NOT called: σ becomes that fixed text, and the
            # WRITE receives it through the SAME `{strategy}` field of the same prompt. Measures how much the writer gets right
            # WITHOUT the finder's strategy. IDENTICAL budget to Aided-Cloud: the `fixed_strategy` trigger
            # goes into the SAME counts as `two_agent_strategy` (strategy_attempts + reset of
            # corrector_attempts, in the return below) — otherwise the control would have a different number of attempts.
            # On re-strategy (Loop 2) it returns the SAME σ: the control has no finder to change its
            #    mind; the writer still receives the history of attempts, as in the real arm.
            # Inert when the variable is empty ⇒ every v1 cell runs byte-identically.
            # σ PER REQUEST (paired arm) takes precedence over the global one (generic arm).
            _fixed = (state.get("fixed_strategy") or os.getenv("FIXED_STRATEGY", "")).strip()
            _cache_hit = (strategy_cache.lookup(raw_sql, dialect=backend.sqlglot_dialect())
                          if (strategy_cache.enabled() and not reflection_errors and not retry_hint
                              and not _fixed)
                          else None)
            if _fixed:
                strategy_out = _fixed
                optimized_sql = None                                                 # the WRITER produces the SQL
                architect_timed_out = False
                reasoning_trace = "[fixed strategy — FIND bypassed (uninformed-writer control, R2-D3)]"
                decomposed_prov = {**decomposed_prov, "trigger": "fixed_strategy", "transform": None}
            elif _cache_hit is not None:
                strategy_out = _cache_hit["strategy"]
                optimized_sql = None                                                 # the WRITER produces the SQL
                architect_timed_out = False
                cached_strategy_id = _cache_hit["id"]
                reasoning_trace = f"[cached strategy {_cache_hit['id']} — {_cache_hit['technique']}; reasoning bypassed (#12)]"
                rules_in_prompt = [f"cache:{_cache_hit['id']}"]                       # PROVENANCE do hit
                decomposed_prov = {**decomposed_prov, "trigger": "cached_strategy", "transform": None}
            else:
                # On re-strategy, passes the previous one + why it failed (unwritable vs no-gain) → proposes something DIFFERENT.
                # BUG #18 (2026-07-19): `reflection_errors` collapsed EVERYTHING into "could not be written" — so
                # when the architect's STRATEGY broke equivalence (S≠1, ITS fault), it was told
                # that the CODER could not write it. Inverted attribution: it concluded "the writer is bad"
                # and switched technique, instead of learning that the chosen transformation does not preserve the result.
                # The correct signal ALWAYS existed (the executor records "Integrity check failed … (S≠1)" in
                # reflection_errors) — it was just flattened on the way back.
                # Behind a toggle: turning it on unconditionally would make EVERY future run incomparable with the matrix
                # already run (all of PG + MySQL M1/M2/M3/M3-A were produced with the old behavior).
                # This is NOT seeding: it reports the FACT that S=1 established ("returned different rows"), never the
                # fix ("use X instead of Y") — the rule is still for the architect to infer.
                _prev_why = ("could not be written" if reflection_errors
                             else ("no gain — try a different technique" if retry_hint else None))
                if reflection_errors and _true_failure_feedback():
                    _blob = " ".join(str(e) for e in reflection_errors).lower()
                    if any(k in _blob for k in ("integrity check failed", "hashes differ", "s≠1",
                                                "different number of rows")):
                        _prev_why = ("your previous strategy WAS written and DID run, but the result set it "
                                     "returned is NOT the same as the original's — the transformation you "
                                     "chose does not preserve equivalence on this data. Propose a strategy "
                                     "whose result set is provably identical.")
                # B-find: schema in the DECISION prompt (SCHEMA_LINKING_FIND) → the FIND targets column/key better.
                sprompt = backend.build_strategy_decision_prompt(
                    raw_sql, explain, hw_hints, state.get("strategy"), _prev_why,
                    schema_context=_schema_block(backend, raw_sql, "SCHEMA_LINKING_FIND"))
                content, thinking, architect_timed_out = _invoke_with_deadline(llm, [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=sprompt),
                ])
                reasoning_trace = (f"<think>\n{thinking}\n</think>\n\n" if thinking else "") + content
                strategy_out = None if architect_timed_out else (content or "").strip()  # the strategy IS the content (no extract_query)
                optimized_sql = None                                                     # the WRITER produces the SQL
                decomposed_prov = {**decomposed_prov, "trigger": "two_agent_strategy", "transform": None}
        else:
            # B-write: schema in the RAW architect's prompt (SCHEMA_LINKING) → does not hallucinate a column/alias while writing.
            prompt = backend.build_fallback_prompt(
                raw_sql, explain, reflection_errors, hw_hints, retry_hint, attempt_history,
                schema_context=_schema_block(backend, raw_sql, "SCHEMA_LINKING"))
            content, thinking, architect_timed_out = _invoke_with_deadline(llm, [
                SystemMessage(content=system_prompt),
                HumanMessage(content=prompt),
            ])
            # reasoning_trace = the model's THINKING (CoT, when reasoning is ON) wrapped in <think>, + the output.
            reasoning_trace = (f"<think>\n{thinking}\n</think>\n\n" if thinking else "") + content
            # On a deadline hit (runaway <think>) the output is truncated → no usable SQL; keep the partial reasoning.
            optimized_sql = None if architect_timed_out else backend.extract_query(content)
            decomposed_prov = {**decomposed_prov, "trigger": "free_form", "transform": None}

    # Cache is stored by the executor node after Phase B approval — not here — to avoid caching invalid rewrites.

    elapsed_ms = round((time.perf_counter() - node_start) * 1000, 1)

    return {
        **state,
        "explain_plan": explain,
        "optimized_sql": optimized_sql,
        "cache_hit": False,
        "retry_hint": None,       # clear; executor will re-set if result is still weak
        "retry_attempts": retry_attempts + (1 if retry_hint else 0),
        "reflection_iterations": iterations + (1 if reflection_errors else 0),
        "inference_ms": round(state.get("inference_ms", 0) + elapsed_ms, 1),
        "suggestions": existing_suggestions,
        "attempt_history": attempt_history,
        "used_fallback": used_fallback,
        "rules_in_prompt": rules_in_prompt,
        "reasoning_trace": reasoning_trace,
        "architect_timed_out": architect_timed_out,  # single-call deadline hit → outcome="timeout" (class-c) in input_router
        "decomposed_provenance": decomposed_prov,   # {transform, trigger, suggestions} — read by Phase 4 provenance
        "from_corrector": False,    # the architect (model) produced this SQL, NOT the corrector — clears any prior flag
        # 2-AGENT: the strategy (None in raw) + counters. New strategy → resets writer_attempts (corrector_attempts).
        "strategy": strategy_out,
        # `fixed_strategy` (R2-D3) counts EXACTLY like `two_agent_strategy` — that is what gives the control
        #    the same attempt budget as Aided-Cloud. Do not remove it from the list.
        **_strategy_counters(state, decomposed_prov.get("trigger")),
        # #12: id of the cache entry when the bypass reused a strategy (the input_router hook reinforces/demotes by it).
        "cached_strategy_id": cached_strategy_id,
        # #12: STICKY flag for the self-improvement curve — True if ANY pass used the cache (does not reset on re-strategy).
        # Separate from cached_strategy_id (per pass, for reinforcement attribution): measures "skipped reasoning at least 1×".
        "used_strategy_cache": bool(cached_strategy_id) or state.get("used_strategy_cache", False),
        "status": "optimized",
    }
