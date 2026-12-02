"""New enquiries: people who are not clients yet ask for a quote, a visit or ideas (a lead)."""
import json
from types import SimpleNamespace

import pytest

from app import agent_graph, enquiry
from app.config import ROOT
from app.guardrails import GuardrailError
from schemas import EmailItem
from tests.fake_llm import FakeLLM

PACK = {e["id"]: e for e in json.loads((ROOT / "sample_inbox" / "enquiry_emails.json").read_text(encoding="utf-8"))}


def email(eid=None, **over):
    base = dict(PACK[eid]) if eid else {"id": "X1", "sender_name": "Sam", "sender_email": "sam@example.com",
                                         "subject": "Quote please", "body": "Can you quote my deck?",
                                         "received_at": "2026-11-20T09:00:00", "attachments": []}
    return EmailItem(**{**base, **over})


def triaged(em, category, actions, project_id=None):
    """Run Person 1's code rules on what a (pretend) agent decided."""
    from tools import ToolContext
    from triage import _agent_result
    ctx = ToolContext(em)
    ctx.actions = [{**a, "email_id": em.id} for a in actions]
    ctx.final = {"category": category, "confidence": 0.9, "reason": "test", "summary": "summary",
                 "project_id": project_id}
    return _agent_result(em, ctx, [])


ENQ = {"type": "enquiry_card", "summary": "wants a bathroom", "work": "bathroom", "address": "", "timing": "",
       "budget": "", "contact_name": "", "phone": ""}


# ---- code rules after the agent ----------------------------------------------------------------

def test_a_stranger_asking_for_a_quote_is_a_new_enquiry():
    r = triaged(email("N01"), "new_enquiry", [ENQ])
    assert r.category == "new_enquiry" and r.route == "enquiry_card"
    assert r.project_id is None and r.project_status == "not_applicable"


def test_job_words_alone_do_not_make_a_stranger_a_client():
    r = triaged(email("N02"), "new_enquiry", [ENQ])      # says "basement" - a word of Tania's project
    assert r.category == "new_enquiry"


def test_a_known_client_is_never_a_new_enquiry():
    r = triaged(email(sender_email="tania.m@example.com", body="Could you quote 4 more pot lights?"),
                "new_enquiry", [ENQ])
    assert r.category == "client_message" and r.route == "email_card" and r.project_id == "tania-basement"
    assert any("Enquiry rule" in n for n in r.notes)


def test_a_client_writing_from_a_new_address_is_a_client_message():
    r = triaged(email(sender_email="k.osei.home@example.net", body="Hi, this is Kwame Osei. Could you also "
                      "quote a deck?"), "new_enquiry", [ENQ])
    assert r.category == "client_message" and r.project_id == "osei-two-unit"


def test_an_enquiry_always_gets_its_card():
    r = triaged(email("N03"), "new_enquiry", [{"type": "ignore", "reason": "?"}])
    assert r.route == "enquiry_card"
    assert any(a["type"] == "enquiry_card" for a in r.actions)
    assert not any(a["type"] == "ignore" for a in r.actions)


def test_rules_baseline_is_unchanged():
    # Person 1's keyword baseline stays as it was (its evaluation numbers are on the slides):
    # new enquiries are recognised by the AI agent, not by keywords.
    from triage import triage_rules
    assert triage_rules(email("N02")).category == "other"


# ---- the reply draft ------------------------------------------------------------------------------

def test_template_reply_offers_a_visit_and_never_a_price():
    card = {"work": "a walk-in shower", "budget": "around $20,000", "contact_name": "Priya Raman"}
    d = enquiry.write_reply(PACK["N01"], card, None)
    assert d["to"] == "priya.raman@example.com" and d["written_by"] == "template"
    assert "site visit" in d["body"] and "$" not in d["body"] and d["flags"] == []
    assert d["body"].startswith("Hi Priya")


class FakeDraft:
    def __init__(self, body):
        self.body, self.kwargs = body, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, **kw):
        self.kwargs = kw
        if isinstance(self.body, Exception):
            raise self.body
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content=json.dumps({"subject": "Your bathroom", "body": self.body})))])


def test_a_price_in_the_ai_draft_is_flagged():
    fake = FakeDraft("Hi Priya, a bathroom like this is usually $18,000. Best regards, Noble Nest Inc.")
    d = enquiry.write_reply(PACK["N01"], {}, (fake, "m"))
    assert d["written_by"] == "AI (m)" and any("price or amount" in f for f in d["flags"])
    assert "temperature" not in fake.kwargs


def test_ai_failure_falls_back_to_the_template():
    d = enquiry.write_reply(PACK["N02"], {"contact_name": "Marcus Lee"}, (FakeDraft(TimeoutError()), "m"))
    assert d["written_by"] == "template" and "Hi Marcus" in d["body"]
    assert any("could not write" in f for f in d["flags"])


# ---- the whole graph and the card -----------------------------------------------------------------

@pytest.fixture
def lead(queue, monkeypatch):
    import sqlite3
    from app.config import settings
    script = {PACK["N01"]["subject"]: [
        [("find_project", {"query": "priya.raman@example.com"})],
        [("create_enquiry_card", {"summary": "Priya Raman wants a bathroom renovation quote.",
                                  "work": "main bathroom: walk-in shower, double vanity, floor tiles",
                                  "address": "22 Sample Court, Waterloo", "timing": "early spring",
                                  "budget": "around $20,000", "contact_name": "Priya Raman", "phone": "555-0101"})],
        [("submit_triage", {"category": "new_enquiry", "confidence": 0.9, "reason": "not a client, asks a quote",
                            "summary": "Priya Raman (new contact) wants a bathroom renovation quote."})]]}
    monkeypatch.setattr(agent_graph, "LLM_OVERRIDE", (FakeLLM(script), "fake-model"))
    with sqlite3.connect(settings.state_dir / "queue.db") as c:
        c.execute("DELETE FROM items")


def test_graph_makes_an_enquiry_card_with_a_reply(lead):
    from app import service
    out = service.run_agent("enquiries", ["N01"])
    assert out["processed"] == ["N01"] and out["cards"] == 1
    card = next(i for i in service.list_items({"enquiry"}))
    assert card.id == "enquiry-N01" and card.kind == "enquiry"
    assert card.payload["enquiry"]["address"] == "22 Sample Court, Waterloo"
    assert card.payload["draft"]["to"] == "priya.raman@example.com"
    assert card.match is None                                     # a lead has no project yet


def test_enquiry_reply_can_be_sent_once_and_only_to_the_sender(lead):
    from app import service
    service.run_agent("enquiries", ["N01"])
    with pytest.raises(GuardrailError):                           # Send needs the second click
        service.decide("enquiry-N01", {"action": "send_reply"})
    with pytest.raises(GuardrailError):                           # nothing to file on a lead
        service.decide("enquiry-N01", {"action": "confirm"})
    done = service.decide("enquiry-N01", {"action": "send_reply", "confirm_send": True,
                                          "reply_body": "Hi Priya, could we visit on Tuesday? Noble Nest Inc."})
    assert done.status == "committed" and "demo mode" in done.outcome["where"]
    with pytest.raises(GuardrailError):                           # never twice
        service.decide("enquiry-N01", {"action": "send_reply", "confirm_send": True})
