"""R2-D4 (2026-12-08) — janela do escritor LOCAL opt-in + telemetria POR CHAMADA.

Garante: (1) sem as variáveis, nada muda (células antigas herdam o default do Ollama); (2) com elas, o
`num_ctx`/`num_predict` vai de facto nas opções do Ollama; (3) cada chamada do writer grava
`prompt_eval_count`, `eval_count` e `done_reason`, acumulando através dos retries."""
from src.pipeline.nodes import corrector as corr


def test_window_off_by_default(monkeypatch):
    monkeypatch.delenv("LOCAL_WRITER_NUM_CTX", raising=False)
    monkeypatch.delenv("LOCAL_WRITER_NUM_PREDICT", raising=False)
    monkeypatch.delenv("FORMALIZER_API_BASE", raising=False)
    assert corr.local_writer_window() == {}
    m = corr._coder_llm("local")
    assert m.num_ctx is None and m.num_predict is None


def test_window_reaches_ollama_options(monkeypatch):
    monkeypatch.setenv("LOCAL_WRITER_NUM_CTX", "16384")
    monkeypatch.setenv("LOCAL_WRITER_NUM_PREDICT", "-1")
    m = corr._coder_llm("local")
    opts = m._chat_params([]).get("options", {})
    assert opts["num_ctx"] == 16384 and opts["num_predict"] == -1


class _R:
    def __init__(self, content, md):
        self.content = content
        self.response_metadata = md
        self.usage_metadata = {"input_tokens": md.get("prompt_eval_count"), "output_tokens": md.get("eval_count")}


def test_per_call_log_accumulates(monkeypatch):
    monkeypatch.setenv("LOCAL_WRITER_NUM_CTX", "16384")
    monkeypatch.setenv("LOCAL_WRITER_NUM_PREDICT", "12288")
    monkeypatch.setenv("WRITER_BACKEND", "local")
    monkeypatch.delenv("FORMALIZER_API_BASE", raising=False)
    original = "SELECT a FROM t WHERE x = 1"
    broken = "SELECT a FROM t2 WHERE x = 1"
    repaired = "SELECT a FROM t WHERE x = 1 AND y = 2"
    md = {"prompt_eval_count": 1500, "eval_count": 9000, "done_reason": "length"}

    class _LLM:
        def invoke(self, _msgs):
            return _R(repaired, md)
    monkeypatch.setattr(corr, "_coder_llm", lambda which=None: _LLM())
    prev = [{"prompt_eval_count": 1, "eval_count": 2, "done_reason": "stop", "writer_ms": 0.0}]
    state = {"raw_sql": original, "optimized_sql": broken, "reflection_errors": ["data_loss"],
             "corrector_attempts": 0, "attempt_history": [], "writer_calls": 1, "writer_call_log": prev}
    out = corr.corrector(state)
    log = out["writer_call_log"]
    assert len(log) == 2 and log[0] == prev[0]                      # acumula através dos retries
    assert (log[1]["prompt_eval_count"], log[1]["eval_count"], log[1]["done_reason"]) == (1500, 9000, "length")
    assert (log[1]["num_ctx"], log[1]["num_predict"]) == (16384, 12288)    # janela efetiva por chamada
    assert out["writer_calls"] == 2 and len(log) == out["writer_calls"]
