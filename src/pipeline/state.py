from typing import NotRequired, TypedDict


class PipelineState(TypedDict):
    raw_sql: str
    status: str
    schema_context: NotRequired[dict]
    hardware_snapshot: NotRequired[dict]
    system_prompt: NotRequired[str]
    explain_plan: NotRequired[dict]
    optimized_sql: NotRequired[str]
    cache_hit: NotRequired[bool]
    reflection_errors: NotRequired[list[str]]
    reflection_iterations: NotRequired[int]
    validation_result: NotRequired[dict]
    approved: NotRequired[bool]
    hw_override: NotRequired[dict]  # optional: inject hardware hints for controlled experiments
    # R2-D3 (EDBT 2027 revision): σ fixed PER REQUEST (paired arm: re-runs the recorded σ of each C1 run).
    # It MUST be declared — LangGraph drops keys outside the schema and the architect would silently call
    #    the real FIND, turning the paired arm into a new C1 without anyone noticing.
    fixed_strategy: NotRequired[str | None]
    retry_attempts: NotRequired[int]      # quality-based retries (separate from error reflection)
    corrector_attempts: NotRequired[int]  # code-model SQL repairs this run (class-b fallback, env-gated CORRECTOR_ENABLED)
    retry_hint: NotRequired[str | None]   # set by executor when approved but improvement is weak
    best_approved_sql: NotRequired[str]       # best result across all attempts (by improvement_pct)
    best_improvement_pct: NotRequired[float]
    best_validation_result: NotRequired[dict] # validation metrics for best_approved_sql
    inference_ms: NotRequired[float]               # cumulative LLM inference time across all architect calls
    index_advisor_inference_ms: NotRequired[float] # LLM inference time for the index_advisor node
    # WRITER COST/LATENCY — the corrector computes these, but until 2026-08-15 they were NOT declared
    # here, so LangGraph dropped them between nodes and the store recorded 0.0 (same failure mode as
    # architect_timed_out and decomposed_provenance below). Consequence: `total_inference_ms` summed
    # ONLY the local components, and NO cost data existed at all — which is why the pro-vs-flash writer
    # ablation had to be decided by a standalone benchmark. Declared so future cells carry both.
    writer_inference_ms: NotRequired[float]   # cumulative writer (coder) latency, accumulated across retries
    writer_tokens_in: NotRequired[int]        # cumulative prompt tokens billed to the writer
    writer_tokens_out: NotRequired[int]       # cumulative completion tokens billed to the writer
    writer_calls: NotRequired[int]            # number of writer API calls (tokens/call is the per-call cost)
    writer_call_log: NotRequired[list[dict]]  # R2-D4: per-call prompt_eval_count / eval_count / done_reason (Ollama)
    suggestions: NotRequired[list[str]]   # advisory observations from the LLM, accumulated across all attempts
    used_fallback: NotRequired[bool]      # True if the rewrite came from the free-form path (no decomposed structure)
    original_measure_cache: NotRequired[dict]  # memoized {hash, err, explain} of the ORIGINAL — invariant across reflection attempts, computed once per run
    rewrite_hints: NotRequired[list[str]] # executor's causal hints (e.g. non-sargable → GIN required), accumulated; fed to index_advisor
    rejected_sql_attempts: NotRequired[list[str]]  # SQLs already rejected this session — detect loops (structural only)
    attempt_history: NotRequired[list[str]]  # every distinct non-empty rewrite attempt (any failure type) — for the B->A discovery feed
    rules_in_prompt: NotRequired[list[str]]  # PROVENANCE: learned-rule names injected into the rewrite prompt (arch B); [] in discovery mode — makes rule attribution auditable
    reasoning_trace: NotRequired[str]        # raw model output of the last free-form attempt (incl. <think>) — transparency + corroborates rule use (NOT proof; ablation is)
    architect_timed_out: NotRequired[bool]   # architect single-call hit ARCHITECT_TIMEOUT_S → outcome="timeout" in input_router. MUST be declared or LangGraph drops it → timeouts misclassified as mechanics_failed
    decomposed_provenance: NotRequired[dict] # {transform, trigger, suggestions} provenance — MUST be declared or it arrives empty at the saver
    from_corrector: NotRequired[bool]        # the corrector (not the model) produced the approved SQL — MUST be declared or corrector_rescued always reads False (matters when the corrector is wired)
    # 2-AGENT (TWO_AGENT_MODE): the architect DECIDES the strategy (does not write SQL) and the writer WRITES from it.
    strategy: NotRequired[str]               # the architect's NL-structured strategy (the FIND in 2-agent mode); persisted even on b→b
    strategy_attempts: NotRequired[int]      # how many DIFFERENT strategies the architect tried (the FIND iterates — Loop 2)
    # #12 validated-strategy cache — MUST be declared or LangGraph drops it between the architect and the input_router
    cached_strategy_id: NotRequired[str | None]   # id of the cache entry reused in the bypass (the router hook reinforces/demotes by it)
    used_strategy_cache: NotRequired[bool]        # STICKY: some pass used the cache (bypass) → strategy_cache_hit in the response (curve)
    writer_used: NotRequired[str]            # WHO wrote the approved SQL: "local:<model>" | "cloud:<model>" — attribution in the store
    adherence: NotRequired[dict | None]      # adherence judge (WRITER_ADHERENCE_CHECK): {verdict, judge_note} — did the writer follow the FIND's technique?
    index_specs: NotRequired[list[dict]]         # Hypothetical_Index_Spec list from index_advisor
    index_reasoning_trace: NotRequired[str]      # CoT of the index_advisor (incl. <think>) — MUST be declared or LangGraph drops it before save
    index_workload_aware: NotRequired[bool]      # generation FORM (per-query vs workload-aware) — MUST be declared or it defaults to False on save (Form 1/2 collide)
    simulation_reports: NotRequired[list[dict]]  # Simulation_Report list from index_simulation_validator
    persuasion_report: NotRequired[dict]         # human-readable index recommendations from persuasion_layer
