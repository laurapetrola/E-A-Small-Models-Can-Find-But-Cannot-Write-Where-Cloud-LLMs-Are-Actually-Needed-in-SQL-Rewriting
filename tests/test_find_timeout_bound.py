"""06/12 (Step 3B, SQLStorm): a FIND that blows past ARCHITECT_TIMEOUT_S must COUNT as an attempt.

Before, in 2-agent mode, the blow-up left `strategy_out=None` ⇒ `strategy_attempts` did not go up but
`corrector_attempts` went back to 0 ⇒ architect → corrector → executor cycle without limit (`ss_25074 run1`
spun for ~11 h). These tests simulate the cycle with the graph's REAL routing and the FIND ALWAYS blowing up.
"""
import src.pipeline.graph as G
from src.pipeline.nodes.architect import _strategy_counters, MAX_REFLECTION_ITERATIONS


def test_timeout_counts_as_strategy_attempt():
    st = {"strategy_attempts": 1, "corrector_attempts": 2}
    out = _strategy_counters(st, "two_agent_strategy")     # FIND pass, with or without a strategy
    assert out == {"strategy_attempts": 2, "corrector_attempts": 0}


def test_non_strategy_trigger_keeps_counters():
    st = {"strategy_attempts": 2, "corrector_attempts": 1}
    assert _strategy_counters(st, "free_form") == {"strategy_attempts": 2, "corrector_attempts": 1}


def _simulate_2agents(monkeypatch, executor_out):
    """architect (always blows up) → corrector (repairs) → executor (`executor_out`) → real route."""
    monkeypatch.setattr(G, "two_agent_mode", lambda: True)
    monkeypatch.setattr(G, "_discovery_mode", lambda: False)
    st = {"strategy_attempts": 0, "corrector_attempts": 0}
    no, passes_find = "architect", 0
    for _ in range(200):
        if no == "architect":
            passes_find += 1
            st.update(_strategy_counters(st, "two_agent_strategy"), strategy=None,
                      architect_timed_out=True, retry_hint=None, reflection_errors=[])
            no = G._route_after_architect(st)
        elif no == "corrector":
            st["corrector_attempts"] += 1
            no = "executor"
        elif no == "executor":
            st.update(executor_out)
            no = G._route_after_executor(st)
        else:
            return passes_find
    raise AssertionError("the cycle did not end in 200 steps — NO LIMIT")


def test_two_agent_loop_terminates_on_no_gain(monkeypatch):
    # the ss_25074 case: the repair passes S=1 but with no gain ⇒ retry_hint ⇒ back to the architect
    passes = _simulate_2agents(monkeypatch, {"reflection_errors": [], "retry_hint": "no gain"})
    assert passes == G.MAX_STRATEGY_ATTEMPTS


def test_two_agent_loop_terminates_on_errors(monkeypatch):
    passes = _simulate_2agents(monkeypatch, {"reflection_errors": ["Syntax error"], "retry_hint": None})
    assert passes == G.MAX_STRATEGY_ATTEMPTS


def test_raw_loop_terminates_when_find_always_times_out(monkeypatch):
    """Raw: the blow-up yields null SQL ⇒ the executor returns 'architect timed out' ⇒ consumes one reflection."""
    monkeypatch.setattr(G, "two_agent_mode", lambda: False)
    monkeypatch.setattr(G, "_discovery_mode", lambda: False)
    monkeypatch.setattr(G, "corrector_enabled", lambda: False)
    st = {"reflection_iterations": 0, "retry_attempts": 0, "reflection_errors": []}
    passes = 0
    no = "architect"
    for _ in range(200):
        if no == "architect":
            passes += 1
            # architect.py: reflection_iterations + (1 if reflection_errors) — the errors of the previous pass
            st["reflection_iterations"] += 1 if st["reflection_errors"] else 0
            st.update(optimized_sql=None, architect_timed_out=True, retry_hint=None)
            no = G._route_after_architect(st)
        elif no == "executor":
            st["reflection_errors"] = ["architect timed out — no output (reasoning over ARCHITECT_TIMEOUT_S)"]
            no = G._route_after_executor(st)
        else:
            break
    else:
        raise AssertionError("raw: cycle without limit")
    assert passes == MAX_REFLECTION_ITERATIONS + 1
