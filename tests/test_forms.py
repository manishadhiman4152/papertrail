"""New project (Dashboard) and Add a quote (Quotes page)."""
import json

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT, settings

NEW = {"name": "Patel Kitchen Reno", "client": "Kishan Patel", "client_email": "Kishan.Patel@example.com",
       "contract": "45,000", "received": "10000", "aliases": "patel, Kitchen Reno, patel"}


@pytest.fixture
def client(queue):
    from app.main import app
    return TestClient(app)


def test_new_project_is_checked_written_and_used_at_once(client):
    real_before = (ROOT / "project_registry.json").read_text(encoding="utf-8")
    r = client.post("/api/projects", json=NEW)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p == {"id": "patel-kitchen-reno", "name": "Patel Kitchen Reno", "client": "Kishan Patel",
                 "client_email": "kishan.patel@example.com", "aliases": ["patel", "kitchen reno"],
                 "contract": "45000.00", "received": "10000.00"}
    saved = json.loads(settings.registry_file.read_text(encoding="utf-8"))
    assert saved[-1]["id"] == "overhead" and saved[-2]["id"] == "patel-kitchen-reno"
    assert (ROOT / "project_registry.json").read_text(encoding="utf-8") == real_before          # demo/tests use a copy
    # used at once by the dashboard, Person 2's matching and Person 1's tools
    row = next(x for x in client.get("/api/dashboard").json()["projects"] if x["project_id"] == "patel-kitchen-reno")
    assert row["pending"] == "35000.00"
    from project_matching import match_project
    assert match_project("Materials for the Patel kitchen reno")["project_id"] == "patel-kitchen-reno"
    import tools
    assert tools.find_project_matches("patel")[0]["project_id"] == "patel-kitchen-reno"
    assert client.get("/api/log").json()[0]["action"] == "project added"


@pytest.mark.parametrize("change, msg", [
    ({"name": "Tania Basement Unit"}, "already exists"),
    ({"id": "harper-deck"}, "already exists"),
    ({"client_email": "not-an-email"}, "email address"),
    ({"contract": "-5"}, "zero or more"),
    ({"contract": "1000", "received": "5000"}, "more than the contract"),
    ({"aliases": "tania"}, "already points to Tania"),
    ({"name": "ab"}, "at least 3"),
])
def test_bad_project_is_refused_and_nothing_written(client, change, msg):
    before = settings.registry_file.read_text(encoding="utf-8")
    r = client.post("/api/projects", json={**NEW, **change})
    assert r.status_code == 400 and msg in r.json()["error"]
    assert settings.registry_file.read_text(encoding="utf-8") == before


def test_quote_by_hand_becomes_a_card_and_is_filed_on_confirm(client):
    pdf = (ROOT / "sample_inbox" / "attachments" / "Q-774.pdf").read_bytes()
    r = client.post("/api/quotes", data={"supplier": "Ferguson Plumbing", "amount": "3,900.00", "tax": "plus_tax",
                                         "valid_until": "2026-12-31", "description": "Rough-in, unit 2",
                                         "project_id": "osei-two-unit"},
                    files={"file": ("ferguson quote.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["kind"] == "quote" and card["status"] == "pending" and card["source"] == "manual"
    assert (card["payload"]["amount"], card["payload"]["tax"], card["payload"]["total"]) == ("3900.00", "507.00", "4407.00")
    assert client.get("/api/ledger/Quotes").json() == []                          # nothing saved yet
    assert client.get(f"/api/items/{card['id']}/source").status_code == 200
    r = client.post(f"/api/items/{card['id']}/action", json={"action": "accept", "project_id": "osei-two-unit"})
    assert r.status_code == 200
    row = client.get("/api/ledger/Quotes").json()[0]
    assert (row["supplier"], row["total"], row["status"]) == ("Ferguson Plumbing", 4407.0, "accepted")
    assert row["quote_file"].startswith("Projects/Osei-Two-Unit/Quotes/")


def test_quote_without_project_or_file_and_bad_inputs(client):
    r = client.post("/api/quotes", data={"supplier": "Cedar & Rail", "amount": "2940", "tax": "included"})
    assert r.status_code == 200
    card = r.json()
    assert card["payload"]["total"] == "2940.00" and card["match"]["project_id"] is None
    r = client.post(f"/api/items/{card['id']}/action", json={"action": "save"})
    assert r.status_code == 400 and "Choose a project" in r.json()["error"]
    assert client.post("/api/quotes", data={"supplier": "X Co", "amount": "lots"}).status_code == 400
    assert client.post("/api/quotes", data={"supplier": "X Co", "amount": "10", "tax": "sometimes"}).status_code == 400
    assert client.post("/api/quotes", data={"supplier": "X Co", "amount": "10", "project_id": "nope"}).status_code == 400
    bad = client.post("/api/quotes", data={"supplier": "X Co", "amount": "10"},
                      files={"file": ("q.pdf", b"<html>", "application/pdf")})
    assert bad.status_code == 400
