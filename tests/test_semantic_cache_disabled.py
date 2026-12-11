"""DISABLE_SEMANTIC_CACHE=on must make the semantic cache fully inert: no lookup (success or failed),
no write to the index, no clear of the cache dir. Uses a tmp CACHE_DIR — never touches the real .cache/,
never calls Ollama."""
import os

import pytest

import src.pipeline.cache.semantic_cache as sc
import src.pipeline.nodes.schema_analyst as sa


@pytest.fixture
def tmp_cache(tmp_path, monkeypatch):
    d = tmp_path / "semantic_cache"
    d.mkdir()
    (d / "index.pkl").write_bytes(b"sentinel")
    monkeypatch.setattr(sc, "CACHE_DIR", str(d))
    return d


@pytest.mark.parametrize("val", ["on", "1", "true", "YES"])
def test_disabled_is_inert(val, tmp_cache, monkeypatch):
    monkeypatch.setenv("DISABLE_SEMANTIC_CACHE", val)

    def _boom(*a, **k):
        raise AssertionError("must not load the index / build embeddings when disabled")

    monkeypatch.setattr(sc.FAISS, "load_local", _boom)
    monkeypatch.setattr(sc, "_get_embeddings", _boom)

    c = sc.SemanticCache()
    assert c.lookup("SELECT 1") is None
    assert c.lookup_failed("SELECT 1") is None
    c.store("SELECT 1", "SELECT 1")
    c.store_failed("SELECT 1", ["x"])
    assert sorted(os.listdir(tmp_cache)) == ["index.pkl"]
    assert (tmp_cache / "index.pkl").read_bytes() == b"sentinel"

    sa._clear_semantic_cache()
    assert (tmp_cache / "index.pkl").read_bytes() == b"sentinel"


def test_enabled_still_loads(tmp_cache, monkeypatch):
    monkeypatch.delenv("DISABLE_SEMANTIC_CACHE", raising=False)
    calls = []
    monkeypatch.setattr(sc, "_get_embeddings", lambda: object())
    monkeypatch.setattr(sc.FAISS, "load_local", lambda *a, **k: calls.append(a) or None)
    sc.SemanticCache()
    assert len(calls) == 1
