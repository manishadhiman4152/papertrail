"""Reading a quote file to fill the Add a quote form (no API key: text rules and a fake model)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import quote_reader
from app.config import ROOT

ATT = ROOT / "sample_inbox" / "attachments"


class FakeReader:
    def __init__(self, reply):
        self.reply, self.kwargs, self.messages = reply, None, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, model, messages, **kw):
        self.kwargs, self.messages = kw, messages
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.reply)))])


def our_quote_pdf(path: Path) -> Path:
    """A fictional quote written BY the company TO a client (like a real one, but invented)."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Ph. 555-010-0000\nEmail: office@noblenest.example.com\nWebsite: www.NobleNestInc.example\n\n"
                     "Client Name: Sam Example\nAddress: 1 Test Street, Kitchener\nDate: Nov 2, 2026\n\n"
                     "Project Name: Basement Bathroom\n1  New tiles\n2  Vanity\n\nTotal Cost of Project : 9,450\n"
                     "Thank you for considering Noble Nest Inc for your construction needs!", fontsize=10)
    doc.save(path)
    return path


@pytest.fixture
def work(tmp_path):
    return tmp_path


def test_supplier_quotes_are_read_without_ai(work):
    q774 = quote_reader.read_quote(ATT / "Q-774.pdf", work)
    assert q774["kind"] == "supplier_quote"
    assert q774["fields"]["supplier"] == "NORTHLINE CONCRETE"
    assert q774["fields"]["amount"] == "7684.00" and q774["fields"]["tax"] == "included"   # total under an HST line
    assert q774["fields"]["project_id"] == "osei-two-unit"                                 # Person 2's matcher
    bw = quote_reader.read_quote(ATT / "BrightWire_Osei-Electrical-Pricing.pdf", work)
    assert bw["fields"]["amount"] == "18900.00" and bw["fields"]["tax"] == "plus_tax"       # "excluding tax"
    cc = quote_reader.read_quote(ATT / "ClearCoat_Tania-Painting-Estimate.pdf", work)
    assert cc["fields"]["amount"] == "7200.00" and cc["fields"]["project_id"] == "tania-basement"


def test_the_companys_own_quote_becomes_a_new_project_suggestion(work):
    r = quote_reader.read_quote(our_quote_pdf(work / "ours.pdf"), work)
    assert r["kind"] == "our_quote" and r["fields"] == {}
    assert r["project"]["client"] == "Sam Example" and r["project"]["contract"] == "9450.00"
    assert "Basement Bathroom" in r["project"]["name"]
    assert any("not a supplier quote" in n for n in r["notes"])


def test_an_invoice_is_pointed_to_upload(work):
    r = quote_reader.read_quote(ATT / "W-30117.pdf", work)
    assert any("looks like an invoice" in n for n in r["notes"])


def test_ai_amount_not_in_the_document_is_dropped(work):
    fake = FakeReader({"kind": "supplier_quote", "issuer": "Northline Concrete", "amount": "$9,999.00",
                       "tax": "plus_tax", "valid_until": "2026-12-18", "description": "Foundation pour"})
    quote_reader.LLM_OVERRIDE = (fake, "fake-model")
    try:
        r = quote_reader.read_quote(ATT / "Q-774.pdf", work)
    finally:
        quote_reader.LLM_OVERRIDE = None
    assert r["read_by"] == "AI (fake-model)"
    assert r["fields"]["amount"] == "" and any("not written in the document" in n for n in r["notes"])
    assert r["fields"]["valid_until"] == "2026-12-18" and r["fields"]["supplier"] == "Northline Concrete"
    assert "temperature" not in fake.kwargs
    assert "<quote_document>" in fake.messages[1]["content"]          # sent as untrusted text


def test_a_photo_is_sent_to_the_ai_as_an_image(work):
    fake = FakeReader({"kind": "supplier_quote", "issuer": "Esso", "amount": "", "tax": "not_stated"})
    quote_reader.LLM_OVERRIDE = (fake, "fake-model")
    try:
        quote_reader.read_quote(ATT / "IMG_2201.jpg", work)
    finally:
        quote_reader.LLM_OVERRIDE = None
    parts = fake.messages[1]["content"]
    assert isinstance(parts, list) and parts[1]["type"] == "image_url"


def test_a_photo_without_ai_asks_to_type(work):
    r = quote_reader.read_quote(ATT / "IMG_2201.jpg", work)
    assert r["kind"] == "unknown" and "type the details" in r["notes"][0]


@pytest.mark.parametrize("text,expected", [("Dec 18, 2026", "2026-12-18"), ("2026-12-18", "2026-12-18"),
                                           ("18/12/2026", "2026-12-18"), ("03/04/2026", ""), ("soon", "")])
def test_dates_are_parsed_by_code(text, expected):
    assert quote_reader.parse_date(text) == expected


def test_api_reads_a_quote_and_refuses_other_files(queue):
    from app.main import app
    c = TestClient(app)
    with open(ATT / "BrightWire_Osei-Electrical-Pricing.pdf", "rb") as f:
        r = c.post("/api/quotes/read", files={"file": ("pricing.pdf", f, "application/pdf")})
    assert r.status_code == 200 and r.json()["fields"]["supplier"] == "BRIGHTWIRE ELECTRICAL"
    assert c.post("/api/quotes/read", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400
