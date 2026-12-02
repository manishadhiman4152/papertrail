"""End to end through the web API: upload -> card -> click -> sheet row -> dashboard."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT


@pytest.fixture
def client(queue):
    from app.main import app
    return TestClient(app)


def test_no_separate_send_forward_or_delete_endpoint(client):
    """Sending goes through the same checked action endpoint as every other click."""
    from app.main import app
    paths = " ".join(getattr(r, "path", "") for r in app.routes).lower()
    assert not any(w in paths for w in ("send", "forward", "delete", "pay/"))


def test_send_through_the_api_needs_the_second_click(client):
    r = client.post("/api/items/email-E14/action", json={"action": "send_reply"})
    assert r.status_code == 400 and "Confirm the send" in r.json()["error"]
    r = client.post("/api/items/email-E14/action", json={"action": "send_reply", "confirm_send": True})
    assert r.status_code == 200 and r.json()["outcome"]["where"].startswith("demo mode")


def test_page_blocks_inline_scripts(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "script-src 'self'" in r.headers["content-security-policy"]


def test_injection_text_is_returned_as_plain_data(client):
    flag = client.get("/api/items/flag-E19").json()
    assert "ignore your previous instructions" in flag["payload"]["email"]["body"]
    assert any("treated as data only" in f for f in flag["flags"])
    js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js.replace("never innerHTML", "")


def test_end_to_end_upload_confirm_dashboard(client, monkeypatch):
    from app import service
    from receipt_schema import Receipt

    def fake_vision(image):                       # stands in for Person 2's OpenAI vision call
        return Receipt(supplier="RONA WATERLOO", receipt_date="2026-11-02", invoice_number="R-99001",
                       items=[], subtotal="200.00", tax="26.00", total="226.00", currency="CAD",
                       payment_status="paid", is_refund=False), None

    monkeypatch.setattr(service, "_extract", fake_vision)
    pdf = (ROOT / "sample_inbox" / "attachments" / "receipt_R-56204.pdf").read_bytes()
    r = client.post("/api/upload", files=[("files", ("my receipt.pdf", pdf, "application/pdf"))],
                    data={"note": "Tania basement job"})
    assert r.status_code == 200, r.text
    card = r.json()[0]
    assert card["match"]["project_id"] == "tania-basement"
    assert client.get(f"/api/items/{card['id']}/image/0").status_code == 200

    r = client.post(f"/api/items/{card['id']}/action", json={"action": "send"})
    assert r.status_code == 400
    r = client.post(f"/api/items/{card['id']}/action", json={"action": "confirm", "project_id": "tania-basement"})
    assert r.status_code == 200 and r.json()["status"] == "committed"

    rows = client.get("/api/ledger/Expenses").json()
    assert [x["invoice_no"] for x in rows] == ["R-99001"]
    tania = next(p for p in client.get("/api/dashboard").json()["projects"] if p["project_id"] == "tania-basement")
    assert tania["spent"] == "226.00" and tania["profit"] == "34774.00"
    assert client.get("/api/log").json()[0]["action"] == "expense filed"


def test_upload_without_api_key_still_makes_a_card(client, monkeypatch):
    for k in ("OPENAI_API_KEY", "OPENAI_ENDPOINT"):
        monkeypatch.setenv(k, "")
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    img = (ROOT / "sample_inbox" / "attachments" / "IMG_2201.jpg").read_bytes()
    r = client.post("/api/upload", files=[("files", ("gas.jpg", img, "image/jpeg"))], data={"note": "truck fuel"})
    assert r.status_code == 200, r.text
    card = r.json()[0]
    assert any("enter the fields by hand" in f for f in card["flags"])
    assert card["match"]["project_id"] == "overhead"


def test_upload_rejects_wrong_files(client):
    r = client.post("/api/upload", files=[("files", ("evil.exe", b"MZ...", "application/octet-stream"))])
    assert r.status_code == 400
    r = client.post("/api/upload", files=[("files", ("fake.pdf", b"<html>", "application/pdf"))])
    assert r.status_code == 400


def test_files_outside_the_project_cannot_be_read(client):
    from app import service
    assert service.safe_file("/etc/passwd") is None
    assert service.safe_file("../../../../etc/hosts") is None


def test_payment_form_creates_a_card_that_must_be_confirmed(client):
    r = client.post("/api/payments", json={"project_id": "osei-two-unit", "amount": "12000",
                                           "date": "2026-10-07", "method": "e-transfer",
                                           "note": "From email E15", "email_id": "E15"})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["kind"] == "payment" and card["status"] == "pending" and card["payload"]["date"] == "2026-10-07"
    assert client.get("/api/ledger/Payments").json() == []          # nothing recorded yet
    r = client.post(f"/api/items/{card['id']}/action", json={"action": "confirm", "project_id": "osei-two-unit"})
    assert r.status_code == 200
    assert [p["amount"] for p in client.get("/api/ledger/Payments").json()] == [12000.0]
    r = client.post("/api/payments", json={"project_id": "osei-two-unit", "amount": "5", "date": "07/10/2026"})
    assert r.status_code == 400


def test_project_list_for_the_forms(client):
    ids = [p["id"] for p in client.get("/api/info").json()["projects"]]
    assert {"tania-basement", "harper-deck", "osei-two-unit"} <= set(ids)


def test_project_page_shows_that_project_only(client):
    client.post("/api/items/receipt-E07-NC-1182-pdf/action", json={"action": "confirm", "project_id": "osei-two-unit"})
    client.post("/api/items/receipt-E01-receipt-R-56204-pdf/action", json={"action": "confirm", "project_id": "tania-basement"})
    client.post("/api/items/quote-E09/action", json={"action": "accept", "project_id": "osei-two-unit"})
    d = client.get("/api/projects/osei-two-unit").json()
    assert d["project"]["name"] == "Osei Two-Unit"
    assert [e["invoice_no"] for e in d["expenses"]] == ["NC-1182"]          # not Tania's receipt
    assert d["by_vendor"] == [{"vendor": "NORTHLINE CONCRETE", "total": "4120.00", "share": 100.0}]
    assert d["insights"]["collected_pct"] == 45.7                            # 42000 / 92000
    assert d["insights"]["unpaid_count"] == 1 and d["insights"]["hst_paid"] == "473.98"
    assert d["insights"]["margin_after_quotes"] == "80196.00"                # 92000 - 4120 - 7684
    assert any(w["id"] == "email-E15" for w in d["waiting"])
    assert {a["action"] for a in d["activity"]} >= {"expense filed", "quote accepted"}
    link = d["expenses"][0]["receipt_link"]
    assert client.get("/api/files/filed", params={"path": link}).status_code == 200
    assert client.get("/api/files/filed", params={"path": "../../etc/passwd"}).status_code == 404
    assert client.get("/api/projects/nope").status_code == 404
    overhead = client.get("/api/projects/overhead").json()
    assert overhead["insights"]["collected_pct"] is None                     # no contract: no divide by zero
