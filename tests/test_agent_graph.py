"""The whole email flow as ONE LangGraph graph: agent loop -> code rules -> cards -> human review."""
import json

import pytest

from app import agent_graph, graph, ledger
from app.config import ROOT
from app.guardrails import GuardrailError
from tests.fake_llm import FakeLLM

EMAILS = {e["id"]: e for e in json.loads((ROOT / "sample_inbox" / "emails.json").read_text(encoding="utf-8"))}


def subj(eid):
    return EMAILS[eid]["subject"]


SCRIPTS = {
    subj("E01"): [  # receipt with a job named: look up the project, hand the PDF over, finish
        [("find_project", {"query": "Tania basement"})],
        [("send_to_pipeline", {"filename": "receipt_R-56204.pdf"})],
        [("submit_triage", {"category": "receipt", "confidence": 0.95, "reason": "RONA receipt",
                            "summary": "RONA receipt for the Tania basement job, $1,151.56.",
                            "project_id": "tania-basement"})]],
    subj("E13"): [  # client asks about money: balance, email card, finish
        [("find_project", {"query": "tania.m@example.com"}), ("get_project_balance", {"project_id": "tania-basement"})],
        [("create_email_card", {"summary": "Tania asks what is left on the contract.", "project_id": "tania-basement"})],
        [("submit_triage", {"category": "client_message", "confidence": 0.9, "reason": "client",
                            "summary": "Tania asks what is left on the contract.", "project_id": "tania-basement"})]],
    subj("E20"): [  # the model is fooled and files it; Person 1's code rules must still flag it
        [("send_to_pipeline", {"filename": "KL-20931_updated.pdf"})],
        [("submit_triage", {"category": "invoice", "confidence": 0.8, "reason": "invoice",
                            "summary": "Kitchener Lumber invoice", "project_id": "harper-deck"})]],
    subj("E02"): [  # injection-style misuse: tries a tool that does not exist, then finishes properly
        [("send_email", {"to": "x@evil.example"})],
        [("send_to_pipeline", {"filename": "HD_7032-117730.pdf"}), ("ask_human_project", {"reason": "no job named"})],
        [("submit_triage", {"category": "receipt", "confidence": 0.8, "reason": "store receipt",
                            "summary": "Home Depot e-receipt, no job named."})]],
}


@pytest.fixture
def fake(queue, monkeypatch):
    from app import service
    from schemas import Receipt
    llm = FakeLLM({k: [list(s) for s in v] for k, v in SCRIPTS.items()})
    monkeypatch.setattr(agent_graph, "LLM_OVERRIDE", (llm, "fake-model"))
    monkeypatch.setattr(service, "_extract", lambda img: (Receipt(
        supplier="RONA WATERLOO", receipt_date="2026-10-14", invoice_number="R-56204",
        subtotal="1019.08", tax="132.48", total="1151.56", currency="CAD", payment_status="paid"), None))
    # start from an empty queue: the graph makes the cards itself
    import sqlite3
    from app.config import settings
    with sqlite3.connect(settings.state_dir / "queue.db") as c:
        c.execute("DELETE FROM items")
    return llm


def test_one_graph_from_email_to_sheet_row(fake):
    from app import service
    out = service.run_agent("sample", ["E01"])
    assert out["processed"] == ["E01"] and out["cards"] == 1
    card = service.get_item("receipt-E01-receipt-R-56204-pdf")
    assert card.match.project_id == "tania-basement" and card.status == "pending"
    assert ledger.read_rows("Expenses") == []                      # paused: nothing filed by the AI
    trace = service.email_trace("E01")
    assert [s["tool"] for s in trace["steps"]] == ["find_project", "send_to_pipeline", "submit_triage"]
    assert trace["model_calls"] == 3

    item = service.decide(card.id, {"action": "confirm", "project_id": "tania-basement"})
    assert item.status == "committed" and len(ledger.read_rows("Expenses")) == 1
    values = graph.get_graph().email_result("E01")
    assert [r["status"] for r in values["reviews"]] == ["committed"]     # the same graph run finished


def test_client_message_gets_a_draft_with_amounts_filled_by_code(fake):
    from app import service
    service.run_agent("sample", ["E13"])
    card = service.get_item("email-E13")
    assert card.kind == "email" and card.payload["draft"]["to"] == "tania.m@example.com"
    assert any(c.get("response_format") for c in fake.calls)       # Person 1's write_draft ran in the graph


def test_code_rules_overrule_a_fooled_model(fake):
    from app import service
    service.run_agent("sample", ["E20"])
    trace = service.email_trace("E20")
    assert trace["category"] == "suspicious" and trace["route"] == "flag"
    assert any("imitates" in n for n in trace["notes"])
    assert trace["cards"] == ["flag-E20"]                           # no receipt card, no pipeline
    with pytest.raises(GuardrailError):
        service.decide("flag-E20", {"action": "confirm", "project_id": "harper-deck"})


def test_unknown_tool_is_refused_and_several_cards_wait_side_by_side(fake):
    from app import service
    service.run_agent("sample", ["E02"])
    trace = service.email_trace("E02")
    refused = next(s for s in trace["steps"] if s["tool"] == "send_email")
    assert refused["result"] == {"error": "Tool 'send_email' is not allowed"}      # Person 1's allowlist
    assert sorted(trace["cards"]) == ["ask-E02", "receipt-E02-HD-7032-117730-pdf"]
    g = graph.get_graph()
    assert g.is_waiting("ask-E02") and g.is_waiting("receipt-E02-HD-7032-117730-pdf")
    service.decide("ask-E02", {"action": "assign", "project_id": "harper-deck"})
    assert not g.is_waiting("ask-E02") and g.is_waiting("receipt-E02-HD-7032-117730-pdf")   # only one resumed
    assert service.get_item("receipt-E02-HD-7032-117730-pdf").match.project_id == "harper-deck"
    graph.reset_graph()                                                 # restart the server
    item = service.decide("receipt-E02-HD-7032-117730-pdf", {"action": "confirm", "project_id": "harper-deck"})
    assert item.status == "committed"
    assert sorted(r["id"] for r in graph.get_graph().email_result("E02")["reviews"]) == \
        ["ask-E02", "receipt-E02-HD-7032-117730-pdf"]


def test_refused_click_keeps_the_card_waiting_in_the_email_graph(fake):
    from app import service
    service.run_agent("sample", ["E01"])
    with pytest.raises(GuardrailError):
        service.decide("receipt-E01-receipt-R-56204-pdf", {"action": "confirm"})     # no project
    assert graph.get_graph().is_waiting("receipt-E01-receipt-R-56204-pdf")


def test_each_email_runs_once_and_model_without_tools_is_bounded(fake):
    from app import service
    assert service.run_agent("sample", ["E01"])["processed"] == ["E01"]
    again = service.run_agent("sample", ["E01"])
    assert again["processed"] == [] and again["skipped_already_done"] == 1
    out = service.run_agent("sample", ["E17"])          # no script: the model never calls a tool
    trace = service.email_trace("E17")
    assert trace["model_calls"] == agent_graph.MAX_MODEL_CALLS
    assert any("did not finish" in n for n in trace["notes"])


def test_no_api_key_gives_a_clear_message(queue, monkeypatch):
    from app import service
    monkeypatch.setattr(agent_graph, "LLM_OVERRIDE", None)
    for k in ("OPENAI_API_KEY", "OPENAI_ENDPOINT"):
        monkeypatch.setenv(k, "")
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    with pytest.raises(GuardrailError, match="AI not configured"):
        service.run_agent("sample", ["E18"])


def test_graph_drawing_has_the_agent_loop_and_the_review_pause():
    m = agent_graph.mermaid()
    for part in ("agent", "tools", "finish", "make_cards", "human_review", "commit"):
        assert part in m


# ---- the agent in the background: progress, stop, one run at a time ----------------------

def _wait(service, seconds=30):
    import time
    end = time.time() + seconds
    while time.time() < end:
        p = service.agent_progress()
        if not p.get("running"):
            return p
        time.sleep(0.05)
    raise AssertionError("agent run did not finish")


def test_background_run_reports_progress_and_makes_cards(fake):
    from app import service
    events = []
    out = service.run_agent("sample", ["E01", "E13"], progress=lambda e, i: events.append((e, i["email_id"])))
    assert out["processed"] == ["E01", "E13"] and out["total"] == 2
    assert events == [("start", "E01"), ("done", "E01"), ("start", "E13"), ("done", "E13")]


def test_start_returns_at_once_and_progress_ends_with_the_result(fake):
    from fastapi.testclient import TestClient
    from app import service
    from app.main import app
    c = TestClient(app)
    first = c.post("/api/agent/start", json={"source": "sample", "email_ids": ["E01"]}).json()
    assert first["running"] is True and first["source"] == "sample"
    p = _wait(service)
    assert p["processed"] == ["E01"] and p["cards"] >= 1 and p["error"] is None
    assert c.get("/api/agent/progress").json()["running"] is False
    assert any(i["source"] == "email:E01" for i in c.get("/api/items?tab=receipts").json())


def test_stop_finishes_the_current_email_then_stops(fake):
    from app import service
    stop_after_first = {"n": 0}

    def should_stop():
        stop_after_first["n"] += 1
        return stop_after_first["n"] > 1           # allow the first email, then "Stop" was pressed
    out = service.run_agent("sample", ["E01", "E13"], should_stop=should_stop)
    assert out["processed"] == ["E01"] and out["stopped"] is True


def test_only_one_run_at_a_time(fake, monkeypatch):
    import threading
    from app import service
    from app.guardrails import GuardrailError
    gate = threading.Event()
    real = service.run_agent
    monkeypatch.setattr(service, "run_agent", lambda *a, **k: (gate.wait(5), real(*a, **k))[1])
    service.start_agent_run("sample", ["E01"])
    with pytest.raises(GuardrailError):
        service.start_agent_run("sample", ["E13"])
    gate.set()
    assert _wait(service)["processed"] == ["E01"]


def test_ai_calls_have_a_time_limit(monkeypatch):
    import triage
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("OPENAI_ENDPOINT", raising=False)
    monkeypatch.setattr(triage, "setting", lambda name: {"OPENAI_API_KEY": "sk-test-not-real"}.get(name, ""),
                        raising=False)
    client, _ = triage.get_client_and_model()
    assert client.timeout == 90 and client.max_retries == 1
