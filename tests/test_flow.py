"""LangGraph pause/resume, the commit step, the ledger and the dashboard."""
from decimal import Decimal

import pytest

from app import graph, ledger
from app.guardrails import GuardrailError

E03 = "receipt-E03-IMG-2201-jpg"


def test_cards_wait_at_the_human_review_pause(queue):
    g = graph.get_graph()
    assert all(g.is_waiting(i.id) for i in queue.list_items())
    assert ledger.read_rows("Expenses") == []          # nothing filed by the AI


def test_e03_handoff_no_row_before_approval_exactly_one_after(queue):
    """Person 2's handoff test (README_person2.md)."""
    assert ledger.read_rows("Expenses") == []
    with pytest.raises(GuardrailError):
        queue.decide(E03, {"action": "send"})           # refused, card stays pending
    assert ledger.read_rows("Expenses") == []
    item = queue.decide(E03, {"action": "confirm", "project_id": "overhead", "edits": {"currency": "CAD"}})
    assert item.status == "committed"
    rows = ledger.read_rows("Expenses")
    assert len(rows) == 1
    row = rows[0]
    assert (row["project"], row["vendor"], row["currency"], row["invoice_no"]) == \
        ("overhead", "ESSO KITCHENER", "CAD", "E-4471")
    assert Decimal(str(row["total"])) == Decimal("100.01") and Decimal(str(row["hst"])) == Decimal("11.51")
    assert row["receipt_link"].startswith("Projects/Overhead/Receipts/")
    with pytest.raises(GuardrailError):
        queue.decide(E03, {"action": "confirm", "project_id": "overhead"})
    assert len(ledger.read_rows("Expenses")) == 1


def test_original_file_is_copied_not_moved(queue, demo_env):
    from app.config import ROOT
    queue.decide(E03, {"action": "confirm", "project_id": "overhead"})
    assert (ROOT / "sample_inbox" / "attachments" / "IMG_2201.jpg").exists()
    assert list((demo_env / "Projects" / "Overhead" / "Receipts").glob("*.jpg"))


def test_same_invoice_twice_is_blocked(queue):
    from app.models import ReviewItem
    first = queue.get_item("receipt-E05-KL-20931-pdf")
    queue.decide(first.id, {"action": "confirm", "project_id": "harper-deck"})
    copy = ReviewItem(id="receipt-UPLOAD-KL", kind="receipt", payload=first.payload, match=first.match)
    copy = queue._add(copy)
    assert any("Possible duplicate" in f for f in copy.flags)
    with pytest.raises(GuardrailError, match="already in the ledger"):
        queue.decide(copy.id, {"action": "confirm", "project_id": "harper-deck"})
    assert len(ledger.read_rows("Expenses")) == 1


def test_discard_writes_nothing(queue):
    item = queue.decide("receipt-E01-receipt-R-56204-pdf", {"action": "discard"})
    assert item.status == "discarded" and ledger.read_rows("Expenses") == []
    assert ledger.read_log()[0]["action"] == "receipt discarded"


def test_paused_cards_survive_a_restart(queue):
    graph.reset_graph()                                 # like stopping the server
    item = queue.decide("receipt-E07-NC-1182-pdf", {"action": "confirm", "project_id": "osei-two-unit"})
    assert item.status == "committed"


def test_ask_project_choice_flows_to_the_receipt_card(queue, demo_env):
    queue.decide("ask-E02", {"action": "assign", "project_id": "harper-deck"})
    assert queue.get_item("receipt-E02-HD-7032-117730-pdf").match.project_id == "harper-deck"
    assert "harper-deck" in (demo_env / "outputs" / "human_decisions.jsonl").read_text(encoding="utf-8")


def test_quotes_are_never_spent_and_summary_uses_person3_formulas(queue):
    queue.decide("quote-E09", {"action": "accept", "project_id": "osei-two-unit"})
    queue.decide("receipt-E07-NC-1182-pdf", {"action": "confirm", "project_id": "osei-two-unit"})
    pay = queue.new_payment("osei-two-unit", "12000", "2026-11-01", "e-transfer", "rough-in draw")
    with pytest.raises(GuardrailError):
        queue.decide(pay.id, {"action": "confirm"})     # project must be chosen explicitly
    queue.decide(pay.id, {"action": "confirm", "project_id": "osei-two-unit"})
    osei = next(p for p in ledger.project_summaries()["projects"] if p["project_id"] == "osei-two-unit")
    assert osei["spent"] == "4120.00"                   # only the invoice, not the quote
    assert osei["accepted_quotes"] == "7684.00"
    assert osei["received"] == "54000.00"               # 42000 registry + 12000 confirmed payment
    assert osei["pending"] == "38000.00"                # 92000 - 54000
    assert osei["profit"] == "49880.00"                 # 54000 - 4120
    assert osei["unpaid_bills"] == "4120.00"


def test_reply_is_saved_as_draft_and_never_sent(queue, demo_env):
    item = queue.decide("email-E13", {"action": "save_draft", "reply_body": "Hi Tania, edited."})
    assert item.outcome["draft"]["body"] == "Hi Tania, edited."
    assert "approved_drafts.jsonl" in [p.name for p in (demo_env / "app_state").iterdir()]


def test_suspicious_email_cannot_be_filed(queue):
    for action in ("confirm", "save", "assign", "save_draft", "send"):
        with pytest.raises(GuardrailError):
            queue.decide("flag-E20", {"action": action, "project_id": "harper-deck"})
    assert queue.decide("flag-E20", {"action": "dismiss"}).status == "discarded"
    assert ledger.read_rows("Expenses") == []


def test_workbook_keeps_person3_column_order(queue):
    """Rows from Mandana's sheets.append_expense / Payslip.py still line up."""
    import sheets
    from app.config import settings
    ledger.ensure_workbook()
    sheets.FILE = str(settings.workbook)
    sheets.append_expense({"project": "harper-deck", "vendor": "Worker A", "date": "2026-11-07", "total": 800})
    harper = next(p for p in ledger.project_summaries()["projects"] if p["project_id"] == "harper-deck")
    assert harper["spent"] == "800.00"


def test_workbook_open_in_excel_gives_a_clear_message(queue, monkeypatch):
    def locked(*a, **k):
        raise PermissionError("locked")
    ledger.ensure_workbook()
    monkeypatch.setattr(ledger, "open", locked, raising=False)
    with pytest.raises(GuardrailError, match="open in another program"):
        queue.decide(E03, {"action": "confirm", "project_id": "overhead"})
    monkeypatch.undo()
    assert queue.get_item(E03).status == "pending"       # nothing half-done
    assert queue.decide(E03, {"action": "confirm", "project_id": "overhead"}).status == "committed"


def test_filing_the_invoice_closes_the_accepted_quote(queue):
    queue.decide("quote-E10", {"action": "accept", "project_id": "harper-deck"})       # Cedar & Rail $3,322.20
    assert [q["review_id"] for q in ledger.open_quotes("harper-deck")] == ["quote-E10"]
    before = next(p for p in ledger.project_summaries()["projects"] if p["project_id"] == "harper-deck")
    assert before["accepted_quotes"] == "3322.20"

    item = queue.decide("receipt-E08-statement-oct-pdf",                                # CR-5521, same order
                        {"action": "confirm", "project_id": "harper-deck", "closes_quote": "quote-E10"})
    assert item.outcome["closed_quote"] == "quote-E10"
    after = next(p for p in ledger.project_summaries()["projects"] if p["project_id"] == "harper-deck")
    assert after["accepted_quotes"] == "0.00" and after["spent"] == "3322.20"       # counted once, not twice
    q = next(r for r in ledger.read_rows("Quotes") if r["review_id"] == "quote-E10")
    assert (q["status"], q["closed_by_invoice"]) == ("invoiced", "CR-5521")
    assert ledger.read_rows("Expenses")[0]["quote_ref"] == "quote-E10"
    assert "quote closed by invoice" in [r["action"] for r in ledger.read_log(3)]


def test_a_quote_cannot_be_closed_twice_or_from_another_project(queue):
    queue.decide("quote-E10", {"action": "accept", "project_id": "harper-deck"})
    queue.decide("quote-E12", {"action": "save", "project_id": "osei-two-unit"})        # saved, not accepted
    with pytest.raises(GuardrailError, match="another project"):
        queue.decide("receipt-E01-receipt-R-56204-pdf",
                     {"action": "confirm", "project_id": "tania-basement", "closes_quote": "quote-E10"})
    with pytest.raises(GuardrailError, match="not an open accepted quote"):
        queue.decide("receipt-E04-Ferguson-payment-F-88213-pdf",
                     {"action": "confirm", "project_id": "osei-two-unit", "closes_quote": "quote-E12"})
    assert ledger.read_rows("Expenses") == []                                           # nothing half-done
    queue.decide("receipt-E08-statement-oct-pdf", {"action": "confirm", "project_id": "harper-deck",
                                                   "closes_quote": "quote-E10"})
    with pytest.raises(GuardrailError, match="not an open accepted quote"):
        queue.decide("receipt-E05-KL-20931-pdf", {"action": "confirm", "project_id": "harper-deck",
                                                  "closes_quote": "quote-E10"})


def test_only_receipts_can_close_quotes(queue):
    with pytest.raises(GuardrailError, match="Only a receipt"):
        queue.decide("quote-E09", {"action": "accept", "project_id": "osei-two-unit", "closes_quote": "x"})


# ---- long-term memory: project matching reads past human decisions first ----

def test_memory_learns_supplier_to_project_and_is_read_first(queue):
    from app import memory
    assert memory.recall("THE HOME DEPOT #7032") is None                       # never filed yet
    # E02 Home Depot: no job named, a human picks Harper (a correction of 'no project')
    queue.decide("receipt-E02-HD-7032-117730-pdf", {"action": "confirm", "project_id": "harper-deck"})
    mem = memory.recall("Home Depot")                                            # same supplier, other spelling
    assert mem["project_id"] == "harper-deck" and "1 of them a correction" in mem["reason"]


def test_upload_uses_memory(queue, monkeypatch):
    from app import service
    from schemas import Receipt
    queue.decide("receipt-E02-HD-7032-117730-pdf", {"action": "confirm", "project_id": "harper-deck"})
    monkeypatch.setattr(service, "_extract", lambda img: (Receipt(
        supplier="THE HOME DEPOT #7032", receipt_date="2026-11-18", invoice_number="7032-120001",
        subtotal="100.00", tax="13.00", total="113.00", currency="CAD"), None))
    from app.config import ROOT
    pdf = (ROOT / "sample_inbox" / "attachments" / "HD_7032-117730.pdf").read_bytes()
    card = service.upload([("hd.pdf", pdf)], note="")[0]                        # no job in the note
    assert card.match.project_id == "harper-deck"
    assert card.match.reason.startswith("Learned from past decisions")


def test_mixed_history_does_not_guess(queue):
    from app import memory
    from app.models import ReviewItem
    queue.decide("receipt-E02-HD-7032-117730-pdf", {"action": "confirm", "project_id": "harper-deck"})
    second = queue.get_item("receipt-E02-HD-7032-117730-pdf").payload
    other = ReviewItem(id="receipt-X-HD", kind="receipt", payload={**second, "receipt": {
        **second["receipt"], "invoice_number": "7032-999"}})
    other = queue._add(other)
    queue.decide(other.id, {"action": "confirm", "project_id": "osei-two-unit"})
    mem = memory.recall("Home Depot")
    assert "project_id" not in mem and "several projects" in mem["note"]


def test_explicit_job_in_the_document_beats_habit(queue):
    from app import memory
    queue.decide("receipt-E01-receipt-R-56204-pdf", {"action": "confirm", "project_id": "tania-basement"})
    match, flags = memory.apply({"project_id": "harper-deck", "reason": "Matched: harper"}, "RONA WATERLOO")
    assert match["project_id"] == "harper-deck" and "past filings" in flags[0]
    match, flags = memory.apply({"project_id": None, "reason": "No project clue found."}, "Rona Waterloo")
    assert match["project_id"] == "tania-basement" and match["source"] == "memory" and flags == []


def test_waiting_card_from_same_supplier_is_updated(queue):
    from app.models import ReviewItem
    first = queue.get_item("receipt-E02-HD-7032-117730-pdf")
    twin = ReviewItem(id="receipt-Y-HD", kind="receipt", payload={**first.payload, "receipt": {
        **first.payload["receipt"], "invoice_number": "7032-555"}})
    twin = queue._add(twin)
    assert not (twin.match and twin.match.project_id)
    queue.decide(first.id, {"action": "confirm", "project_id": "harper-deck"})
    assert queue.get_item("receipt-Y-HD").match.project_id == "harper-deck"


def test_old_saved_state_is_upgraded_and_cards_still_work(queue, demo_env):
    """A version-1 state (paused cards in the old graph shape) must not break clicks."""
    from app import graph, service
    from app.config import settings
    graph.reset_graph()
    (settings.state_dir / "state_version.txt").unlink(missing_ok=True)
    ck = settings.state_dir / "checkpoints.db"
    ck.write_bytes(b"old format")                     # stands in for the old checkpoint file
    for f in settings.state_dir.glob("checkpoints.db-*"):
        f.unlink()
    moved = service.upgrade_state()
    assert moved == len(service.list_items())
    assert (settings.state_dir / "checkpoints.before-v2.db").exists()
    item = service.decide(E03, {"action": "confirm", "project_id": "overhead"})
    assert item.status == "committed"
    assert service.upgrade_state() is None             # only once
