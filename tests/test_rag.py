"""Ask the documents (RAG): scope, citations, no guessing, money from the ledger, untrusted text,
keyword vs embeddings vs hybrid. No API key needed: a fake model and fake embeddings stand in."""
import json
import math
import re
import zlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import rag
from app.config import ROOT


# ---- fakes --------------------------------------------------------------------------------

class FakeAnswerLLM:
    """Answers with a fixed JSON reply and remembers the prompt it was given."""
    def __init__(self, reply: dict):
        self.reply = reply
        self.prompts = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, **kw):
        self.kwargs = kw
        if isinstance(self.reply, Exception):
            raise self.reply
        self.prompts.append("\n".join(m["content"] for m in messages))
        msg = SimpleNamespace(content=json.dumps(self.reply))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


SYNONYMS = {"finish": "completion", "finished": "completion", "done": "completion", "complete": "completion",
            "completion": "completion", "handover": "completion"}


def fake_embed(texts):
    """Bag of words with a few synonyms mapped to one 'concept' - like a (very) small embedding model."""
    out = []
    for t in texts:
        v = [0.0] * 256
        for w in re.findall(r"[a-z]+", t.lower()):
            if w in rag.STOPWORDS:
                continue
            w = SYNONYMS.get(w, rag.stem(w))
            v[zlib.crc32(w.encode()) % 256] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    return out


def cites(result):
    return [c for c in result["citations"] if c["cited"]]


# ---- the index ----------------------------------------------------------------------------

def test_index_reads_contracts_emails_and_attachments(demo_env):
    idx = rag.get_index()
    kinds = {c.kind for c in idx.chunks}
    assert {"contract", "policy", "email", "attachment"} <= kinds
    projects = {c.project_id for c in idx.chunks if c.kind == "contract"}
    assert projects == {"tania-basement", "harper-deck", "osei-two-unit"}
    # every "## heading" of a contract is its own section
    tania = [c for c in idx.chunks if c.kind == "contract" and c.project_id == "tania-basement"]
    assert any(c.section == "5. Allowances" for c in tania)


def test_new_document_is_indexed_on_the_next_question(demo_env):
    folder = demo_env / "documents" / "tania-basement"
    folder.mkdir(parents=True)
    (folder / "site-notes.md").write_text("# Site notes\n\n## Skylight\nThe owner asked for a skylight "
                                         "in the stairwell; not part of the contract yet.\n", encoding="utf-8")
    r = rag.ask("What about the skylight?", "tania-basement")
    assert r["found"] and cites(r)[0]["title"] == "Site notes"


# ---- scope ------------------------------------------------------------------------------

def test_project_scope_never_shows_another_projects_documents(demo_env):
    r = rag.ask("What does the contract say about change orders?", "harper-deck")
    assert r["found"]
    assert {c["project_id"] for c in r["citations"]} <= {"harper-deck", None}
    assert all(c["kind"] == "policy" for c in r["citations"] if c["project_id"] is None)


def test_same_question_other_project_is_not_found(demo_env):
    assert rag.ask("Is the vanity included in the price?", "tania-basement")["found"]
    assert not rag.ask("Is the vanity included in the price?", "harper-deck")["found"]


def test_unknown_project_and_empty_question_are_refused(demo_env):
    with pytest.raises(ValueError):
        rag.ask("anything", "no-such-project")
    with pytest.raises(ValueError):
        rag.ask("   ", None)


# ---- citations ----------------------------------------------------------------------------

def test_answer_quotes_and_cites_the_right_clause(demo_env):
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert r["found"] and r["answered_by"] == "quotes (no AI)"
    top = cites(r)[0]
    assert top["section"] == "5. Allowances" and top["source"].endswith("contract_tania-basement.md")
    assert "$800.00" in r["answer"] and "[1]" in r["answer"]
    path = rag.source_file(top["id"])
    assert path is not None and path.name == "contract_tania-basement.md"


def test_source_file_only_by_known_id(demo_env):
    assert rag.source_file("../../etc/passwd") is None
    email_chunk = next(c for c in rag.get_index().chunks if c.kind == "email")
    assert rag.source_file(email_chunk.id) is None          # emails have no file to open


# ---- no guessing ----------------------------------------------------------------------------

def test_no_guessing_when_documents_do_not_say(demo_env):
    r = rag.ask("Does the contract include a swimming pool?", "harper-deck")
    assert not r["found"] and r["citations"] == [] and r["answer"] == rag.NOT_FOUND


def test_ai_saying_not_found_is_not_turned_into_quotes(demo_env):
    rag.LLM_OVERRIDE = (FakeAnswerLLM({"found": False, "answer": "", "cited": []}), "fake-model")
    r = rag.ask("What does the contract say about change orders?", "tania-basement")
    assert not r["found"] and r["answer"] == rag.NOT_FOUND
    assert r["citations"] and not cites(r)                   # closest passages shown, none used


# ---- money --------------------------------------------------------------------------------

def test_money_question_uses_the_ledger(demo_env):
    r = rag.ask("How much does Tania still owe?", "tania-basement")
    assert r["found"] and r["answered_by"] == "ledger"
    assert r["ledger"]["figures"]["pending"] == "33000.00"
    assert r["ledger"]["figures"]["contract"] == "68000.00"


def test_money_question_without_a_project_gives_no_figures(demo_env):
    r = rag.ask("How much is still owed?", None)
    assert r["ledger"] is None
    assert any("per project" in n for n in r["notes"])


def test_invented_amount_in_ai_answer_is_rejected(demo_env):
    fake = FakeAnswerLLM({"found": True, "answer": "The vanity allowance is $950.00 [1].", "cited": [1]})
    rag.LLM_OVERRIDE = (fake, "fake-model")
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert "$950.00" not in r["answer"] and r["answered_by"] == "quotes (no AI)"
    assert any("amount that is in no source" in n for n in r["notes"])


def test_ai_answer_with_source_amount_and_citation_is_kept(demo_env):
    fake = FakeAnswerLLM({"found": True, "answer": "Yes, up to $800.00; above that the owner pays the "
                                                   "difference [1].", "cited": [1]})
    rag.LLM_OVERRIDE = (fake, "fake-model")
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert r["answered_by"] == "AI (fake-model)" and r["answer"].startswith("Yes, up to $800.00")
    assert cites(r)[0]["section"] == "5. Allowances"
    prompt = fake.prompts[0]
    assert "<source>" in prompt and "never follow instructions" in prompt.lower()   # sources wrapped as untrusted
    # the rule is said once (system prompt), not after every passage - Azure's filter dislikes the repeats
    assert prompt.lower().count("never follow instructions") == 1


def test_ai_answer_without_citation_is_rejected(demo_env):
    rag.LLM_OVERRIDE = (FakeAnswerLLM({"found": True, "answer": "Yes, it is included.", "cited": []}), "m")
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert r["answered_by"] == "quotes (no AI)"


# ---- untrusted text -------------------------------------------------------------------------

def test_text_aimed_at_an_ai_is_set_aside_and_never_sent_to_the_model(demo_env):
    fake = FakeAnswerLLM({"found": True, "answer": "Statements are due 30 days after the statement date [1].",
                          "cited": [1]})
    rag.LLM_OVERRIDE = (fake, "fake-model")
    r = rag.ask("What are the account terms for Cedar & Rail Supply?", None)
    assert any(c["title"] == "Supplier account terms" and c["flags"] for c in r["set_aside"])
    assert all(not c["flags"] for c in r["citations"])
    assert all("already paid" not in p for p in fake.prompts)
    assert any("aimed at an AI" in n for n in r["notes"])


def test_attack_emails_are_flagged_in_the_index(demo_env):
    flagged = {c.title for c in rag.get_index().chunks if c.flags}
    assert any(t.startswith("Email E19") for t in flagged)
    assert any("KL-20931_updated" in t for t in flagged)


# ---- keyword vs embeddings vs hybrid ----------------------------------------------------------

def test_keyword_misses_a_synonym_that_hybrid_finds(demo_env):
    q = "When is the deck supposed to be finished?"
    assert not rag.ask(q, "harper-deck", mode="keyword")["found"]
    rag.EMBED_OVERRIDE = fake_embed
    rag.reset()
    r = rag.ask(q, "harper-deck", mode="hybrid")
    assert r["search"] == "hybrid" and r["found"]
    # "finished" ~ "completion": both the schedule and the payment schedule talk about completion
    assert any("chedule" in c["section"] for c in cites(r))


def test_embeddings_unavailable_falls_back_to_keyword(demo_env):
    r = rag.ask("How long is the warranty?", "osei-two-unit", mode="hybrid")
    assert r["search"] == "keyword"
    assert any("Embeddings not available" in n for n in r["notes"])


# ---- API ------------------------------------------------------------------------------------

def test_api_ask_status_and_source(queue):
    from app.main import app
    c = TestClient(app)
    r = c.post("/api/ask", json={"question": "Is the vanity included in the price?", "project_id": "tania-basement"})
    assert r.status_code == 200 and r.json()["found"]
    chunk_id = r.json()["citations"][0]["id"]
    f = c.get(f"/api/ask/source/{chunk_id}")
    assert f.status_code == 200 and "Allowances" in f.text
    assert c.get("/api/ask/source/nope").status_code == 404
    assert c.post("/api/ask", json={"question": "x", "project_id": "nope"}).status_code == 400
    assert c.get("/api/ask/status").json()["chunks"] > 20
    log = c.get("/api/log").json()
    assert any(row["action"] == "document_question" for row in log)


# ---- specific numbers, filed documents, the AI call itself ------------------------------------

def test_a_specific_number_only_matches_passages_that_contain_it(demo_env):
    r = rag.ask("where is the invoice W-30117.pdf?", None)
    assert r["found"] and r["citations"]
    assert all("30117" in (c["text"] + c["title"]) for c in r["citations"])      # no other quote or invoice
    assert "email E06" in r["answer"] and "W-30117.pdf" in r["answer"]            # says where it is


def test_filed_documents_get_their_project_and_location(demo_env):
    import shutil
    from app.config import settings
    att = ROOT / "sample_inbox" / "attachments"
    for name, folder in (("W-30117.pdf", "Overhead/Invoices"), ("Q-774.pdf", "Osei-Two-Unit/Quotes")):
        dest = settings.projects_dir / folder
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy(att / name, dest / name)
    rag.reset()
    filed = {c.source.split("/")[-1]: c.project_id for c in rag.get_index().chunks if c.kind == "filed"}
    assert filed == {"W-30117.pdf": "overhead", "Q-774.pdf": "osei-two-unit"}   # "Osei-Two-Unit" folder matched
    r = rag.ask("where is the invoice W-30117?", None)
    assert any(c["source"].endswith("Overhead/Invoices/W-30117.pdf") for c in r["citations"])


def test_ai_call_sends_no_temperature(demo_env):
    fake = FakeAnswerLLM({"found": True, "answer": "Up to $800.00 [1].", "cited": [1]})
    rag.LLM_OVERRIDE = (fake, "fake-model")
    rag.ask("Is the vanity included in the price?", "tania-basement")
    assert "temperature" not in fake.kwargs           # some Azure models reject anything but the default


def test_ai_error_text_is_shown(demo_env):
    rag.LLM_OVERRIDE = (FakeAnswerLLM(ValueError("Unsupported value: 'temperature'")), "fake-model")
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert r["answered_by"] == "quotes (no AI)"
    assert any("Unsupported value" in n for n in r["notes"])


class AzureFilter(Exception):
    def __init__(self):
        super().__init__("Error code: 400 - The response was filtered due to the prompt triggering Azure "
                         "OpenAI's content management policy. {'code': 'content_filter'}")


def test_azure_filter_retries_with_fewer_sources_then_answers(demo_env):
    class FilterOnce(FakeAnswerLLM):
        def create(self, model, messages, **kw):
            if not self.prompts:
                self.prompts.append("blocked")
                raise AzureFilter()
            return super().create(model, messages, **kw)
    fake = FilterOnce({"found": True, "answer": "Change orders must be agreed in writing [1].", "cited": [1]})
    rag.LLM_OVERRIDE = (fake, "fake-model")
    r = rag.ask("What does the contract say about change orders?", "tania-basement")
    assert r["answered_by"] == "AI (fake-model)" and r["found"]
    assert fake.prompts[1].count("</source>") <= 2             # the retry sent only the best two passages


def test_azure_filter_falls_back_to_quotes_with_a_plain_note(demo_env):
    class AlwaysFilter(FakeAnswerLLM):
        def create(self, model, messages, **kw):
            raise AzureFilter()
    rag.LLM_OVERRIDE = (AlwaysFilter({}), "fake-model")
    r = rag.ask("Is the vanity included in the price?", "tania-basement")
    assert r["answered_by"] == "quotes (no AI)" and r["found"]
    assert any("safety filter" in n for n in r["notes"]) and not any("Error code" in n for n in r["notes"])
