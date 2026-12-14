"""Regression test for the ORDER bug (fixed_bugs.md #8) — the executor must put the timeout LOWER BOUND
into `timing` BEFORE it calls cost_gate_error, otherwise the gate sees improvement_pct=None and VETOES a
valid, faster rewrite on a planner-cost increase.

This is the integration-level companion to test_cost_gate.py. test_cost_gate.py checks cost_gate_error in
ISOLATION — but it could only ever pass a `timing` that ALREADY had the lower bound, so it could not catch
the real bug, which was that the executor computed the lower bound AFTER the gate. Here we drive the whole
executor() node with a fake backend shaped like q1 on MySQL (original TIMES OUT, decorrelated rewrite is
fast, planner cost BALLOONS) and assert the rewrite is approved — which only holds if the lower bound
reaches the gate. The fake delegates cost_gate_error to the REAL relational gate so the ordering is what
is under test, not a re-implementation of the gate.
"""
import pytest

import src.pipeline.nodes.executor as executor_mod
from src.pipeline.backends.relational.postgres.postgres import PostgresBackend

_TIMEOUT = "canceling statement due to statement timeout"
_REAL_GATE = PostgresBackend()  # construction does not touch the DB (see test_cost_gate.py)

RAW = "select c_customer_id from customer where x in (select correlated ...)"  # shape only; never executed
OPT = "with t as (select ... group by ...) select c_customer_id from t join ..."


class _FakeBackend:
    """Mimics the q1/MySQL shape: original sample-hash TIMES OUT; optimized is fast (25.3s); planner
    UNDER-costs the original (143k) and OVER-costs the rewrite (4.76M) — the cost-model inversion that
    makes cost_reduced=False and would trigger the veto if the lower bound were missing at gate time."""

    def __init__(self, sf1_equivalent=True, opt_exec_ms=25308.0, with_cost=True,
                 sf1_raw_ms=1000.0, sf1_opt_ms=200.0, opt_sample_times_out=False,
                 orig_fullscale_hash=None, is_float=False):
        self._sf1_equivalent = sf1_equivalent
        self._opt_exec_ms = opt_exec_ms   # time of the optimized query's EXPLAIN ANALYZE at FULL SCALE (120000 = hit the ceiling = MySQL)
        self._with_cost = with_cost       # False = no cost (cost gate does not fire) — models MySQL's real false land
        self._sf1_raw_ms = sf1_raw_ms     # time at SF1 (perf fallback): original × optimized
        self._sf1_opt_ms = sf1_opt_ms
        self._opt_sample_times_out = opt_sample_times_out  # the OPTIMIZED query also blows past sample_hash (slow MySQL)
        self._orig_fullscale_hash = orig_fullscale_hash    # None = original BLOWS UP at full scale; str = COMPLETES with this hash
        self._is_float = is_float          # is_float_threshold_comparison → provisional tag (#17)

    def is_float_threshold_comparison(self, sql):
        return self._is_float

    def validate_syntax(self, sql):
        return True, None

    def check_structural_integrity(self, raw, opt):
        return []

    def extract_references(self, sql):
        return {"customer"}  # same set both sides → no extra refs

    def is_timeout_error(self, err):
        return err == _TIMEOUT

    def sample_hash(self, sql, timeout_s=None, uri=None):
        if uri:  # SF1 verification instance — the original runs fine here and adjudicates equivalence
            if sql == RAW:
                return "V_SAME", None
            return ("V_SAME" if self._sf1_equivalent else "V_DIFF"), None
        if sql == RAW:  # full-scale original: COMPLETES with a hash if configured, else TIMES OUT (no baseline)
            return (self._orig_fullscale_hash, None) if self._orig_fullscale_hash else (None, _TIMEOUT)
        if self._opt_sample_times_out:  # slow engine: optimized ALSO times out → no hash, no measurement
            return None, _TIMEOUT
        return "OPT_HASH", None  # optimized produces a hash fast

    def explain(self, sql):  # cost-only (instant) for the timed-out original
        return {"plan": {"Node Type": "CorrelatedSubplan"}, "total_cost": 143458.6}

    def explain_analyze(self, sql, timeout_s=None, uri=None):
        if uri:  # SF1 (perf fallback) — small data completes; models distinct original × optimized
            if self._sf1_raw_ms is None:  # SF1 ALSO blows up → cannot measure there either
                return {"plan": {}, "execution_time_ms": None, "error": "sf1 timeout"}
            return {"plan": {}, "total_cost": 1.0, "execution_time_ms": (self._sf1_raw_ms if sql == RAW else self._sf1_opt_ms)}
        # RAW vs OPT get DIFFERENT plan signatures so the plan-identity gate doesn't short-circuit when the
        # original completes at full scale (the retired-override test). In the timeout tests this branch is
        # only ever hit for OPT (RAW uses cost-only explain()), so the distinction is inert there.
        node = "CorrelatedSubplan" if sql == RAW else "HashAggregate"
        return {"plan": {"Node Type": node}, "total_cost": 4763286.11, "execution_time_ms": self._opt_exec_ms}

    def get_total_cost(self, explain):
        return explain.get("total_cost") if self._with_cost else None

    def top_node_actual_rows(self, explain):
        return None  # skip the cardinality cross-check (original timed out → no actual rows)

    def cost_gate_error(self, original_cost, optimized_cost, timing):
        return _REAL_GATE.cost_gate_error(original_cost, optimized_cost, timing)


@pytest.fixture
def _wire(monkeypatch):
    monkeypatch.setattr(executor_mod, "SemanticCache", lambda *a, **k: type("X", (), {"store": lambda *a, **k: None})())
    monkeypatch.setenv("VERIFY_DB_URI", "postgresql://verify")  # enables the SF1 adjudication path
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "300")       # floor 300s → lower bound mirrors the real 91.56%
    monkeypatch.setenv("OPTIMIZED_FAST_TIMEOUT_S", "120")
    monkeypatch.delenv("APPLY_HEURISTICS", raising=False)


def test_timeout_faster_rewrite_with_cost_increase_is_approved(_wire, monkeypatch):
    """THE ORDER BUG: original times out, rewrite is ~91% faster (lower bound), planner cost +3000×.
    The lower bound must reach the cost gate → no veto → approved. SF1 confirms equivalence."""
    monkeypatch.setattr(executor_mod, "get_backend", lambda: _FakeBackend(sf1_equivalent=True))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is True, f"valid faster rewrite was rejected: {out.get('reflection_errors')}"
    et = out["validation_result"]["execution_time"]
    assert et.get("improvement_lower_bound_pct") is not None and et["improvement_lower_bound_pct"] > 0
    # round((300000-25308)/300000*100,2) == 91.56 — the exact figure from the real q1/MySQL record
    assert et["improvement_lower_bound_pct"] == pytest.approx(91.56, abs=0.01)


def test_cost_veto_never_fires_even_when_rewrite_is_wrong(_wire, monkeypatch):
    """The retraction guard: if SF1 proves the rewrite WRONG, it is rejected on EQUIVALENCE — never on
    cost — and the speed-up claim (lower bound) is retracted, not reported for a wrong rewrite."""
    monkeypatch.setattr(executor_mod, "get_backend", lambda: _FakeBackend(sf1_equivalent=False))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is False
    errs = " ".join(out.get("reflection_errors") or []).lower()
    assert "integrity check failed" in errs           # rejected for being WRONG
    assert "cost increase" not in errs                 # NEVER vetoed on cost
    et = out["validation_result"]["execution_time"]
    assert "improvement_lower_bound_pct" not in et     # speed-up claim retracted for the wrong rewrite


def test_sf1_perf_fallback_lands_when_fullscale_times_out(_wire, monkeypatch):
    """PERF FALLBACK on SF1 (2026-07-14, MySQL): original times out AND the rewrite's full-scale EXPLAIN
    ANALYZE also hits the ceiling (no gain, no lower-bound). The SAME 'timeout → SF1' rule the equivalence
    uses now measures PERFORMANCE on SF1, where both complete (raw 1000ms, opt 200ms → 80%) → a REAL land,
    flagged perf_scale=SF1. This is what turns MySQL's hollow lands into honest, measured ones."""
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "120")   # floor 120000 == opt_exec_ms → NO full-scale lower-bound
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, opt_exec_ms=120000.0, with_cost=False,
                                             sf1_raw_ms=1000.0, sf1_opt_ms=200.0))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is True
    assert out.get("best_approved_sql") == OPT              # LANDS via the SF1-measured gain
    et = out["validation_result"]["execution_time"]
    assert et.get("improvement_pct") == pytest.approx(80.0, abs=0.5)
    assert et.get("perf_scale") == "SF1"                    # honest: gain measured on the verification instance


def test_optimized_timeout_floor_is_NOT_a_lower_bound(_wire, monkeypatch):
    """FALSE-LAND ROOT CAUSE (2026-07-15, MySQL M1): when the OPTIMIZED also times out, its EXPLAIN
    ANALYZE returns the fast-timeout value (~OPTIMIZED_FAST_TIMEOUT_S=30s) as execution_time_ms — a
    FLOOR, not a measurement. The old lower-bound code only checked `floor(45s) > optimized_ms(30s)` and
    computed a BOGUS (45-30)/45 = 33% "gain" with nothing behind it — this made q7/q38/q69 hollow-land
    3/3 with opt_ms≈30000. A timed-out optimized MUST NOT yield a full-scale lower bound; the run must
    fall to the SF1-perf fallback and land ONLY on the real SF1-measured gain (here 80%, perf_scale=SF1)."""
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "45")    # original floor 45s
    monkeypatch.setenv("OPTIMIZED_FAST_TIMEOUT_S", "30")     # optimized fast-timeout floor 30s (< 45)
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, opt_exec_ms=30000.0, with_cost=False,
                                             opt_sample_times_out=True, sf1_raw_ms=1000.0, sf1_opt_ms=200.0))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    et = out["validation_result"]["execution_time"]
    # the 33% floor-vs-floor artifact must NEVER appear
    assert et.get("improvement_lower_bound_pct") != pytest.approx(33.33, abs=1.0)
    # it lands ONLY via the honest SF1-measured gain
    assert out.get("best_approved_sql") == OPT
    assert et.get("improvement_pct") == pytest.approx(80.0, abs=0.5)
    assert et.get("perf_scale") == "SF1"


def test_opt_explain_floor_with_ok_sample_is_not_a_lower_bound(_wire, monkeypatch):
    """FALSE-LAND #16b (2026-07-16, MySQL M2): the optimized's SAMPLE_HASH SUCCEEDS (optimized_timed_out
    False) but its EXPLAIN ANALYZE FLOORS at OPTIMIZED_FAST_TIMEOUT (opt_ms≈30000) — the two time out
    INDEPENDENTLY. #16 only checked optimized_timed_out (the sample signal), so it let opt_ms=30000 (a
    FLOOR from the explain) become a lower bound vs the original's 45s floor → the 33.3% floor-vs-floor came
    back by another route (real record: q1 run2). The lower bound must require the optimized EXPLAIN ANALYZE
    to have COMPLETED (opt_ms below ITS OWN budget). Here it floored → NO lb → SF1-perf lands it honestly."""
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "45")   # original floor 45s
    monkeypatch.setenv("OPTIMIZED_FAST_TIMEOUT_S", "30")    # optimized EXPLAIN ANALYZE budget 30s
    # sample of OPT succeeds (opt_sample_times_out=False) BUT its explain floors at 30000; SF1 gives 80%
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, opt_exec_ms=30000.0, with_cost=False,
                                             opt_sample_times_out=False, sf1_raw_ms=1000.0, sf1_opt_ms=200.0))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    et = out["validation_result"]["execution_time"]
    assert et.get("improvement_lower_bound_pct") != pytest.approx(33.33, abs=1.0)  # no floor-vs-floor
    assert et.get("improvement_lower_bound_pct") is None                          # opt explain floored → no lb
    assert out.get("best_approved_sql") == OPT                                    # lands via SF1 instead
    assert et.get("perf_scale") == "SF1"


def test_optimized_timeout_floor_no_sf1_is_NOT_a_land(_wire, monkeypatch):
    """Same root cause, but no SF1 gain measurable either (SF1 also times out) → NO gain evidence
    anywhere → must NOT land, despite S=1. The bogus 33% floor-vs-floor must not resurrect it."""
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "45")
    monkeypatch.setenv("OPTIMIZED_FAST_TIMEOUT_S", "30")
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, opt_exec_ms=30000.0, with_cost=False,
                                             opt_sample_times_out=True, sf1_raw_ms=None))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out.get("best_approved_sql") is None
    et = out["validation_result"]["execution_time"]
    assert et.get("improvement_lower_bound_pct") is None
    assert et.get("improvement_pct") is None


def test_fullscale_definitive_mismatch_not_overturned_by_sf1(_wire, monkeypatch):
    """RETIRED OVERRIDE (#17): the full-scale original COMPLETES (hash 'ORIG20') and its result DIFFERS from
    the rewrite → S≠1 DEFINITIVE. The old `scale_divergence` path let SF1 (equivalent) OVERTURN this and
    ACCEPT — the q30 false-accept. Now the completing scale is the sole authority: a definitive full-scale
    S≠1 STANDS (reject), SF1 is NOT consulted to overturn it. `scale_divergence` must be False (retired)."""
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, orig_fullscale_hash="ORIG20"))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is False                       # definitive S≠1 → rejected, no SF1 override
    errs = " ".join(out.get("reflection_errors") or []).lower()
    assert "integrity check failed" in errs
    assert out["validation_result"].get("scale_divergence") is False


def test_float_threshold_sf1_only_land_is_tagged_provisional(_wire, monkeypatch):
    """PROVISIONAL TAG (#17): original TIMES OUT → S=1 established ONLY on SF1, AND the query compares against
    a float aggregate (`> avg/sum`). It still LANDS (equivalence + lower-bound gain), but is flagged
    `float_sensitive_sf1_only=True` — SF1 is too small to exercise the scale-dependent float divergence
    (q1 holds at scale; its twin q30 does not). The tag is metadata, never a gate."""
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, is_float=True))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is True                        # still a land (equivalence + gain)
    assert out["validation_result"].get("float_sensitive_sf1_only") is True


def test_nonfloat_sf1_only_land_is_not_tagged(_wire, monkeypatch):
    """CONTROL: same SF1-only land but NON-float predicate → NOT tagged. The provisional flag is specific to
    float-threshold comparisons; ordinary rewrites verified on SF1 are clean lands (no scale-fragility)."""
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, is_float=False))
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is True
    assert out["validation_result"].get("float_sensitive_sf1_only") is False


def test_no_gain_evidence_anywhere_is_NOT_a_land(_wire, monkeypatch):
    """FALSE-LAND guard (2026-07-14): full-scale times out AND even the SF1 fallback can't measure (SF1 also
    times out) → NO gain evidence (improvement_pct None, no lower-bound). Even though S=1 holds, it MUST NOT
    be a land — best_approved_sql unset (→ no_gain). This is the hole that made MySQL show 10/21 hollow
    lands (all opt_ms≈timeout, zero measured gain, yet 'rewrite_correct')."""
    monkeypatch.setenv("EXPLAIN_ANALYZE_TIMEOUT_S", "120")
    monkeypatch.setattr(executor_mod, "get_backend",
                        lambda: _FakeBackend(sf1_equivalent=True, opt_exec_ms=120000.0, with_cost=False,
                                             sf1_raw_ms=None))  # SF1 also times out → no perf anywhere
    out = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})

    assert out["approved"] is True                          # S=1 holds (SF1) — equivalence is fine
    assert out.get("best_approved_sql") is None             # but NO gain evidence → NOT a land
    et = out["validation_result"]["execution_time"]
    assert et.get("improvement_pct") is None and et.get("improvement_lower_bound_pct") is None
    assert "no speedup could be measured" in (out.get("retry_hint") or "").lower()


def test_sf1_original_hash_memoized_across_candidates(_wire, monkeypatch):
    """2026-12-08: the ORIGINAL's hash at SF1 is invariant within the run ⇒ it is computed ONCE. The second candidate
    (same `original_measure_cache` returned by the first) does not hash the original at SF1 again
    (on q1 that is ~95 s per candidate); the optimized query is still hashed every time."""
    calls = []
    fb = _FakeBackend(sf1_equivalent=True)
    _orig_sample = fb.sample_hash
    def _counting(sql, timeout_s=None, uri=None):
        if uri:
            calls.append((sql, timeout_s))
        return _orig_sample(sql, timeout_s=timeout_s, uri=uri)
    fb.sample_hash = _counting
    monkeypatch.setattr(executor_mod, "get_backend", lambda: fb)
    monkeypatch.delenv("VERIFY_SAMPLE_HASH_TIMEOUT_S", raising=False)
    out1 = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT})
    cache = out1["original_measure_cache"]
    assert cache.get("verify_orig_hash") == "V_SAME"
    out2 = executor_mod.executor({"raw_sql": RAW, "optimized_sql": OPT, "original_measure_cache": cache})
    raw_calls = [c for c in calls if c[0] == RAW]
    assert len(raw_calls) == 1                               # original at SF1: only once
    assert len([c for c in calls if c[0] == OPT]) == 2       # optimized: once per candidate
    assert all(t == 120 for _, t in calls)                   # new default of the SF1 budget
    assert out2["approved"] is True
