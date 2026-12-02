"""Test setup: every test gets its own empty folder, so real files are never touched."""
import pytest

from app import graph
from app.config import settings


@pytest.fixture
def demo_env(tmp_path, monkeypatch):
    """A fresh demo: Person 1 + 2 output files built from the fictional sample inbox."""
    monkeypatch.delenv("PAPERTRAIL_TODAY", raising=False)
    graph.reset_graph()
    settings.configure(tmp_path, demo=True, suffix="", mode="agent")
    settings.gmail_drafts = False
    from app.demo_data import build_demo
    build_demo(settings.outputs)
    yield tmp_path
    graph.reset_graph()


@pytest.fixture
def queue(demo_env):
    from app import service
    service.sync()
    return service


@pytest.fixture(autouse=True)
def rag_offline(monkeypatch):
    """The document search never calls the real AI or embeddings in tests (even if .env has a key)."""
    monkeypatch.setenv("PAPERTRAIL_RAG_OFFLINE", "1")
    from app import rag
    rag.LLM_OVERRIDE = None
    rag.EMBED_OVERRIDE = None
    rag.reset()
    yield
    rag.LLM_OVERRIDE = None
    rag.EMBED_OVERRIDE = None
    rag.reset()
