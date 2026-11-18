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
