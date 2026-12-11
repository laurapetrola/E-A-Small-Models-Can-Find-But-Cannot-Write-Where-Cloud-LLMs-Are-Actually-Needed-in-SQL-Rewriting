"""06/12 (Passo 3B, SQLStorm): um FIND que estoura ARCHITECT_TIMEOUT_S tem de CONTAR como tentativa.

Antes, no modo 2-agentes, o estouro deixava `strategy_out=None` ⇒ `strategy_attempts` não subia mas
`corrector_attempts` voltava a 0 ⇒ ciclo architect → corretor → executor sem limite (a `ss_25074 run1`
girou ~11 h). Estes testes simulam o ciclo com o roteamento REAL do grafo e o FIND a estourar SEMPRE.
"""
import src.pipeline.graph as G
from src.pipeline.nodes.architect import _strategy_counters, MAX_REFLECTION_ITERATIONS


def test_timeout_counts_as_strategy_attempt():
    st = {"strategy_attempts": 1, "corrector_attempts": 2}
    out = _strategy_counters(st, "two_agent_strategy")     # passe do FIND, com ou sem estratégia
    assert out == {"strategy_attempts": 2, "corrector_attempts": 0}


def test_non_strategy_trigger_keeps_counters():
    st = {"strategy_attempts": 2, "corrector_attempts": 1}
    assert _strategy_counters(st, "free_form") == {"strategy_attempts": 2, "corrector_attempts": 1}


def _simular_2agentes(monkeypatch, executor_out):
    """architect (estoura sempre) → corrector (repara) → executor (`executor_out`) → rota real."""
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
    raise AssertionError("o ciclo não terminou em 200 passos — SEM LIMITE")


def test_two_agent_loop_terminates_on_no_gain(monkeypatch):
    # o caso da ss_25074: a reparação passa o S=1 mas sem ganho ⇒ retry_hint ⇒ volta ao architect
    passes = _simular_2agentes(monkeypatch, {"reflection_errors": [], "retry_hint": "no gain"})
    assert passes == G.MAX_STRATEGY_ATTEMPTS


def test_two_agent_loop_terminates_on_errors(monkeypatch):
    passes = _simular_2agentes(monkeypatch, {"reflection_errors": ["Syntax error"], "retry_hint": None})
    assert passes == G.MAX_STRATEGY_ATTEMPTS


def test_raw_loop_terminates_when_find_always_times_out(monkeypatch):
    """Raw: o estouro dá SQL nulo ⇒ o executor devolve 'architect timed out' ⇒ consome uma reflexão."""
    monkeypatch.setattr(G, "two_agent_mode", lambda: False)
    monkeypatch.setattr(G, "_discovery_mode", lambda: False)
    monkeypatch.setattr(G, "corrector_enabled", lambda: False)
    st = {"reflection_iterations": 0, "retry_attempts": 0, "reflection_errors": []}
    passes = 0
    no = "architect"
    for _ in range(200):
        if no == "architect":
            passes += 1
            # architect.py: reflection_iterations + (1 if reflection_errors) — os erros do passe anterior
            st["reflection_iterations"] += 1 if st["reflection_errors"] else 0
            st.update(optimized_sql=None, architect_timed_out=True, retry_hint=None)
            no = G._route_after_architect(st)
        elif no == "executor":
            st["reflection_errors"] = ["architect timed out — no output (reasoning over ARCHITECT_TIMEOUT_S)"]
            no = G._route_after_executor(st)
        else:
            break
    else:
        raise AssertionError("raw: ciclo sem limite")
    assert passes == MAX_REFLECTION_ITERATIONS + 1
