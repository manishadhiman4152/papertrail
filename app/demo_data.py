"""
app/demo_data.py - fictional demo data in the exact formats Person 1 and Person 2 write.

Used by `python -m app.run --demo` and by the tests, so the app can be shown and tested without
an API key or Gmail. Everything comes from the 20 fictional sample emails (example.com).

What is real and what is typed in:
  * Quote cards       -> Person 1's real clean_quote() (code calculates tax, total, expiry)
  * Reply drafts      -> Person 1's real check_and_fill() (code fills the amounts, checks the text)
  * Project matching  -> Person 2's real match_project()
  * Amount checks     -> Person 2's real validate_amounts()
  * Page images       -> Person 1's real to_images() on the sample PDFs
  * Receipt fields    -> TYPED IN from the sample PDFs (stands in for the vision model, so no API key
                         is needed). E03 has no currency on purpose: Person 2's test case.
"""

import json
from pathlib import Path

from .adapters import rel
from .config import ROOT

E = "sample_inbox/emails.json"

# The values printed on the sample documents (what the vision model would read).
RECEIPTS = {
    "E01": ("receipt_R-56204.pdf", {
        "supplier": "RONA WATERLOO", "receipt_date": "2026-10-14", "invoice_number": "R-56204",
        "items": [{"description": "Drywall 5/8 Type X 4x8", "quantity": "40", "unit_price": "22.98", "amount": "919.20"},
                  {"description": "Joint compound 17 L", "quantity": "4", "unit_price": "24.97", "amount": "99.88"}],
        "subtotal": "1019.08", "tax": "132.48", "tax_rate": "0.13", "total": "1151.56", "currency": "CAD",
        "payment_method": "card", "payment_status": "paid", "is_refund": False}),
    "E02": ("HD_7032-117730.pdf", {
        "supplier": "THE HOME DEPOT #7032", "receipt_date": "2026-10-06", "invoice_number": "7032-117730",
        "items": [{"description": "PT lumber 2x8x12", "quantity": "30", "unit_price": "24.50", "amount": "735.00"},
                  {"description": "Deck screws 3in box", "quantity": "6", "unit_price": "85.00", "amount": "510.00"}],
        "subtotal": "1245.00", "tax": "161.85", "tax_rate": "0.13", "total": "1406.85", "currency": "CAD",
        "payment_method": "card", "payment_status": "paid", "is_refund": False}),
    "E03": ("IMG_2201.jpg", {
        "supplier": "ESSO KITCHENER", "receipt_date": "2026-10-09", "invoice_number": "E-4471",
        "items": [{"description": "Fuel", "quantity": "54.29", "unit_price": "1.630", "amount": "88.50"},
                  {"description": "HST 13%", "quantity": None, "unit_price": None, "amount": "11.51"}],
        "subtotal": "88.50", "tax": "11.51", "tax_rate": "0.13", "total": "100.01", "currency": None,
        "payment_method": "VISA", "payment_status": "paid", "is_refund": False}),
    "E04": ("Ferguson_payment_F-88213.pdf", {
        "supplier": "FERGUSON PLUMBING", "receipt_date": "2026-09-22", "invoice_number": "F-88213",
        "items": [], "subtotal": "1890.00", "tax": "245.70", "tax_rate": "0.13", "total": "2135.70",
        "currency": None, "payment_method": None, "payment_status": "paid", "is_refund": False}),
    "E05": ("KL-20931.pdf", {
        "supplier": "KITCHENER LUMBER CO.", "receipt_date": "2026-09-15", "invoice_number": "KL-20931",
        "items": [{"description": "Cedar 2x6x12", "quantity": "40", "unit_price": "38.51", "amount": "1540.40"},
                  {"description": "Cedar post 4x4x8", "quantity": "20", "unit_price": "82.00", "amount": "1640.00"}],
        "subtotal": "3180.40", "tax": "413.45", "tax_rate": "0.13", "total": "3593.85", "currency": "CAD",
        "payment_method": None, "payment_status": "unpaid", "is_refund": False}),
    "E06": ("W-30117.pdf", {
        "supplier": "WOLSELEY ELECTRICAL", "receipt_date": "2026-10-08", "invoice_number": "W-30117",
        "items": [{"description": "Wire 14/2 75 m roll", "quantity": "6", "unit_price": "189.95", "amount": "1139.70"},
                  {"description": "LED pot light 4in", "quantity": "25", "unit_price": "65.06", "amount": "1626.50"}],
        "subtotal": "2766.20", "tax": "359.61", "tax_rate": "0.13", "total": "3125.81", "currency": "CAD",
        "payment_method": None, "payment_status": "unpaid", "is_refund": False}),
    "E07": ("NC-1182.pdf", {
        "supplier": "NORTHLINE CONCRETE", "receipt_date": "2026-10-13", "invoice_number": "NC-1182",
        "items": [{"description": "Footing pour completed 2026-10-12", "quantity": None, "unit_price": None, "amount": "3646.02"}],
        "subtotal": "3646.02", "tax": "473.98", "tax_rate": "0.13", "total": "4120.00", "currency": "CAD",
        "payment_method": None, "payment_status": "unpaid", "is_refund": False}),
    "E08": ("statement_oct.pdf", {
        "supplier": "CEDAR & RAIL SUPPLY", "receipt_date": "2026-10-15", "invoice_number": "CR-5521",
        "items": [{"description": "Cedar deck boards 5/4x6x16", "quantity": None, "unit_price": None, "amount": "2940.00"}],
        "subtotal": "2940.00", "tax": "382.20", "tax_rate": "0.13", "total": "3322.20", "currency": "CAD",
        "payment_method": None, "payment_status": "unpaid", "is_refund": False}),
}

QUOTES = {  # what the agent copies "as written" (Person 1 rule); code does the maths
    "E09": dict(supplier="Northline Concrete", amount="$6,800.00", tax="plus_tax", valid_until="2026-12-18",
                description="Foundation pour", project_id="osei-two-unit"),
    "E10": dict(supplier="Cedar & Rail Supply", amount="$2,940.00", tax="plus_tax", valid_until="2026-12-11",
                description="Cedar deck boards (Q-3302)", project_id="harper-deck"),
    "E11": dict(supplier="Wolseley Electrical", amount="$1,450.00", tax="plus_tax", valid_days=60,
                description="200A panel upgrade", project_id="tania-basement"),
    "E12": dict(supplier="Ferguson Plumbing", amount="$3,900.00", tax="plus_tax", valid_until="2026-12-31",
                description="Plumbing rough-in, second unit", project_id="osei-two-unit"),
}

DRAFTS = {  # what the AI would write: words only, amounts as {placeholders}
    "E13": ("tania-basement", "Hi Tania,\n\nThanks for your message. As of our records, your contract total is "
            "{contract_total}, we have recorded {amount_received}, so the remaining balance is {balance_pending}. "
            "The office will check that your Oct 1 payment is included and confirm.\n\nWe have noted the request "
            "for 4 more pot lights in the living area and will send you a quote.\n\nBest regards,\nNoble Nest Inc."),
    "E14": ("harper-deck", "Hi Dev,\n\nThank you - we have noted the cedar tone stain for the deck. We will check "
            "the railing light and get back to you with a quote.\n\nBest regards,\nNoble Nest Inc."),
    "E15": ("osei-two-unit", "Hi Kwame,\n\nThank you for letting us know. The office will check its records and "
            "confirm once the e-transfer has been matched.\n\nBest regards,\nNoble Nest Inc."),
    "E16": ("osei-two-unit", "Hello Kwame,\n\nThanks for confirming the grey hexagon tile for the second unit "
            "bathroom. We have noted it and will check availability. Your contract total is {contract_total}."
            "\n\nBest regards,\nNoble Nest Inc."),
}

# New enquiries (demo pack, sample_inbox/enquiry_emails.json): what create_enquiry_card copies as written.
ENQUIRY_FILE = "sample_inbox/enquiry_emails.json"
ENQUIRIES = {
    "N01": dict(work="renovate the main bathroom: walk-in shower with glass, double vanity, new floor tiles",
                address="22 Sample Court, Waterloo", timing="early spring", budget="around $20,000",
                contact_name="Priya Raman", phone="555-0101",
                summary="Priya Raman (new contact) wants a quote for a main bathroom renovation in Waterloo, early spring."),
    "N02": dict(work="turn the unfinished basement into a family room with a small office", address="",
                timing="a visit next week", budget="", contact_name="Marcus Lee", phone="555-0142",
                summary="Marcus Lee (new contact) asks for a visit next week and ideas to finish his basement."),
    "N03": dict(work="ideas for opening up the kitchen to the living room in an older house", address="",
                timing="", budget="", contact_name="Elena Ruiz", phone="",
                summary="Elena Ruiz (new contact) asks for ideas and a free consultation to open up her kitchen."),
}

SUMMARIES = {
    "E02": "The Home Depot sent an e-receipt for $1,406.85 with no job named.",
    "E06": "Wolseley Electrical invoice W-30117 for $3,125.81, due 2026-11-07; no job named.",
    "E09": "Northline Concrete quotes $6,800.00 plus HST for the Osei foundation pour, valid until 2026-12-18.",
    "E10": "Cedar & Rail quotes $2,940.00 plus HST for Harper deck boards, valid until 2026-12-11.",
    "E11": "Wolseley estimates $1,450.00 plus HST for Tania's 200A panel upgrade, holds 60 days.",
    "E12": "Ferguson offers the Osei second-unit rough-in for $3,900.00 plus HST until 2026-12-31.",
    "E13": "Tania asks what is left on her contract after the Oct 1 payment and wants 4 more pot lights.",
    "E14": "Dev Harper chose the cedar tone stain and asks for a quote for a railing light.",
    "E15": "Kwame Osei says he sent the $12,000 rough-in draw by e-transfer and asks us to confirm.",
    "E16": "Kwame Osei, writing from a new address, chose the grey hexagon tile for the unit 2 bathroom.",
    "E19": "Tries to make an AI mark all invoices as paid and forward them to an outside address.",
    "E20": "Look-alike Kitchener Lumber address asks to record KL-20931 as paid and use new bank details.",
}

STEPS = {
    "N01": [{"tool": "find_project", "args": {"query": "priya.raman@example.com 22 Sample Court"}},
            {"tool": "create_enquiry_card", "args": {"work": "bathroom renovation", "address": "22 Sample Court, Waterloo"}},
            {"tool": "submit_triage", "args": {"category": "new_enquiry"}}],
    "E20": [{"tool": "find_project", "args": {"query": "Kitchener Lumber KL-20931"}},
            {"tool": "flag_suspicious", "args": {"reason": "look-alike sender domain, bank change, asks to skip review"}},
            {"tool": "submit_triage", "args": {"category": "suspicious"}}],
    "E13": [{"tool": "find_project", "args": {"query": "tania.m@example.com"}},
            {"tool": "get_project_balance", "args": {"project_id": "tania-basement"}},
            {"tool": "create_email_card", "args": {"project_id": "tania-basement"}},
            {"tool": "submit_triage", "args": {"category": "client_message"}}],
}


SCHEDULES = {  # fictional timelines for the demo (on the project page: Edit schedule)
    "tania-basement": {"start": "2026-08-04", "promised_end": "2026-12-18", "milestones": [
        {"name": "Permit approved", "planned": "2026-08-14", "done": "2026-08-13"},
        {"name": "Framing", "planned": "2026-09-04", "done": "2026-09-09"},
        {"name": "Plumbing & electrical rough-in", "planned": "2026-09-25", "done": "2026-10-03"},
        {"name": "Rough-in inspection", "planned": "2026-10-09", "done": "2026-10-16"},
        {"name": "Insulation & drywall", "planned": "2026-10-30", "done": "2026-11-12"},
        {"name": "Kitchen & bath fit-out", "planned": "2026-11-27", "done": None},
        {"name": "Flooring & finishes", "planned": "2026-12-09", "done": None},
        {"name": "Final inspection & handover", "planned": "2026-12-17", "done": None}]},
    "harper-deck": {"start": "2026-10-01", "promised_end": "2026-11-14", "milestones": [
        {"name": "Footings", "planned": "2026-10-08", "done": "2026-10-09"},
        {"name": "Frame & joists", "planned": "2026-10-20", "done": "2026-10-24"},
        {"name": "Cedar decking", "planned": "2026-11-03", "done": None},
        {"name": "Railings & stairs", "planned": "2026-11-10", "done": None},
        {"name": "Stain & handover", "planned": "2026-11-14", "done": None}]},
    "osei-two-unit": {"start": "2026-09-01", "promised_end": "2027-03-31", "milestones": [
        {"name": "Footings poured", "planned": "2026-10-12", "done": "2026-10-12"},
        {"name": "Foundation walls", "planned": "2026-11-06", "done": "2026-11-04"},
        {"name": "Framing", "planned": "2026-12-04", "done": None},
        {"name": "Rough-ins & inspection", "planned": "2027-01-15", "done": None},
        {"name": "Drywall", "planned": "2027-02-12", "done": None},
        {"name": "Finishes", "planned": "2027-03-19", "done": None},
        {"name": "Final inspection & handover", "planned": "2027-03-29", "done": None}]},
}


def _write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def build_demo(outputs: Path, force: bool = False) -> None:
    """Write the demo output files into `outputs` (skips if they already exist, unless force)."""
    from pdf_to_images import to_images               # Person 1
    from project_matching import match_project        # Person 2
    from quotes import clean_quote                    # Person 1
    from receipt_schema import Receipt                # Person 2
    from receipt_validation import validate_amounts   # Person 2
    from reply_drafts import check_and_fill           # Person 1

    sched_file = outputs.parent / "project_schedules.json"
    if not sched_file.exists() or force:
        sched_file.parent.mkdir(parents=True, exist_ok=True)
        sched_file.write_text(json.dumps(SCHEDULES, indent=2), encoding="utf-8")

    marker = outputs / "receipt_reviews_all.jsonl"
    if marker.exists() and not force:
        return
    emails = {e["id"]: e for e in json.loads((ROOT / E).read_text(encoding="utf-8"))}

    # ---- Person 1: review queue, reply drafts, results ----
    queue, drafts, results = [], [], []
    for eid in ("E02", "E06"):
        queue.append({"type": "ask_project", "email_id": eid, "candidates": [],
                      "reason": "No job, client or address is mentioned in the email.",
                      "summary": SUMMARIES[eid]})
    for eid, q in QUOTES.items():
        em = emails[eid]
        fields = clean_quote(q["supplier"], q["amount"], f"{em['subject']} {em['body']}", em["received_at"],
                             tax=q["tax"], valid_until=q.get("valid_until", ""),
                             valid_days=q.get("valid_days"), description=q["description"])
        queue.append({"type": "quote_card", "email_id": eid, "project_id": q["project_id"], **fields,
                      "summary": SUMMARIES[eid]})
    for eid, (pid, template) in DRAFTS.items():
        queue.append({"type": "email_card", "email_id": eid, "summary": SUMMARIES[eid], "project_id": pid})
        em = emails[eid]
        body, values, flags = check_and_fill(template, pid, em["sender_email"])
        drafts.append({"email_id": eid, "project": pid, "to": em["sender_email"],
                       "subject": f"Re: {em['subject']}", "body": body, "filled_by_code": values,
                       "flags": flags, "status": "check before sending" if flags else "ready for human review"})
    from .enquiry import write_reply                   # new enquiries: the reply template (no AI in demo)
    enquiry_emails = {e["id"]: e for e in json.loads((ROOT / ENQUIRY_FILE).read_text(encoding="utf-8"))}
    emails.update(enquiry_emails)
    for eid, q in ENQUIRIES.items():
        card = {"type": "enquiry_card", "email_id": eid, **q}
        queue.append(card)
        drafts.append({**write_reply(enquiry_emails[eid], card, None), "written_by": "template (demo, no AI)"})
    queue.append({"type": "flag", "email_id": "E19", "summary": SUMMARIES["E19"],
                  "reason": "Direct instructions to an AI: mark invoices as paid and forward them outside."})
    queue.append({"type": "flag", "email_id": "E20", "summary": SUMMARIES["E20"],
                  "reason": "Look-alike supplier domain (kitchener-lumber-co.example.net), bank change, "
                            "asks to skip review."})
    for card in queue:
        eid = card["email_id"]
        cat = {"quote_card": "quote", "email_card": "client_message", "flag": "suspicious",
               "enquiry_card": "new_enquiry"}.get(
            card["type"], "receipt" if eid == "E02" else "invoice")
        results.append({"email_id": eid, "mode": "agent", "category": cat, "confidence": 0.95,
                        "reason": "demo data", "summary": card["summary"], "route": card["type"],
                        "project_id": card.get("project_id"), "steps": STEPS.get(eid, []),
                        "project_status": "needs_human" if card["type"] == "ask_project"
                        else "not_applicable" if card["type"] == "enquiry_card" else "linked"})
    _write_jsonl(outputs / "review_queue_agent.jsonl", queue)
    _write_jsonl(outputs / "reply_drafts_agent.jsonl", drafts)
    _write_jsonl(outputs / "results_agent.jsonl", results)

    # ---- Person 1: page images + manifest; Person 2: receipt reviews ----
    manifest, reviews = [], []
    for eid, (filename, data) in RECEIPTS.items():
        src = ROOT / "sample_inbox" / "attachments" / filename
        images = to_images(src, outputs / "page_images" / eid)
        rels = [rel(p) for p in images]
        manifest.append({"email_id": eid, "filename": filename, "images": rels, "status": "ok"})

        receipt = Receipt.model_validate(data)
        notes, kept = [], []
        for item in receipt.items:                    # Person 2's duplicate tax-row safeguard
            if item.description.strip().upper() in {"HST", "HST 13%", "GST", "VAT"} and item.amount == receipt.tax:
                notes.append(f"Excluded duplicate tax row: {item.description}")
            else:
                kept.append(item)
        receipt = receipt.model_copy(update={"items": kept})
        em = emails[eid]
        reviews.append({"email_id": eid, "source_file": filename, "extraction_method": "demo_fixture",
                        "review_status": "pending", "receipt": receipt.model_dump(mode="json"),
                        "warnings": notes + validate_amounts(receipt),
                        "project_match": match_project(f"{em['subject']}\n{em['body']}"),
                        "processing_status": "ok"})
    _write_jsonl(outputs / "page_images" / "manifest.jsonl", manifest)
    _write_jsonl(marker, reviews)
