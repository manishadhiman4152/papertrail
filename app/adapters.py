"""
app/adapters.py - turn Person 1 and Person 2 output files into review cards (Person 4, Manisha).

Person 1 (MJ) writes, in outputs/:
    review_queue_<mode><suffix>.jsonl   email_card / quote_card / flag / ask_project
    reply_drafts_<mode><suffix>.jsonl   reply drafts for client messages
    results_<mode><suffix>.jsonl        every triage decision + the agent's steps
Person 2 (Berin) writes:
    receipt_reviews_all.jsonl           extracted receipt, warnings, project match
    page_images/manifest<suffix>.jsonl  (from Person 1) which page images belong to which file

Every text field from an email or a document is UNTRUSTED. It is cleaned here (clean_text) and
the browser shows it as plain text only.
"""

import json
import re
from pathlib import Path

from receipt_schema import Receipt                    # Person 2's model
from receipt_validation import validate_amounts      # Person 2's checks

from .config import ROOT, settings
from .guardrails import clean_text, validate_output
from .models import MatchSuggestion, ReviewItem

TAX_LABELS = {"HST", "HST 13%", "GST", "VAT"}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue                        # a broken line must not stop the whole queue
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:40]


# ---------------------------------------------------------------------------------------
# Emails and attachments
# ---------------------------------------------------------------------------------------

def load_emails() -> dict[str, dict]:
    """All emails the agent may have seen: sample, unseen, the enquiry demo pack and the Gmail copy, by id."""
    emails = {}
    files = [ROOT / "sample_inbox" / "emails.json", ROOT / "sample_inbox" / "unseen_emails.json",
             ROOT / "sample_inbox" / "enquiry_emails.json",
             settings.outputs / "gmail_inbox.json", ROOT / "outputs" / "gmail_inbox.json"]
    for f in files:
        if f.exists():
            try:
                for e in json.loads(f.read_text(encoding="utf-8", errors="replace")):
                    emails.setdefault(e["id"], e)
            except (ValueError, KeyError, TypeError):
                continue
    return emails


def email_view(email: dict | None) -> dict:
    """The fields of an email that the card shows - cleaned, as plain text."""
    if not email:
        return {}
    return {
        "sender_name": clean_text(email.get("sender_name"), 200),
        "sender_email": clean_text(email.get("sender_email"), 200),
        "subject": clean_text(email.get("subject"), 300),
        "body": clean_text(email.get("body"), 5000),
        "received_at": clean_text(email.get("received_at"), 40),
        "attachments": [clean_text(a.get("filename"), 200) for a in email.get("attachments") or []],
    }


def find_attachment(email_id: str, filename: str) -> Path | None:
    """The original file: sample inbox folder, or inbox_attachments/<email id>/ for Gmail."""
    if not filename:
        return None
    candidates = [ROOT / "sample_inbox" / "attachments" / filename,
                  ROOT / "inbox_attachments" / email_id / re.sub(r"[^A-Za-z0-9._-]", "_", filename)]
    return next((c for c in candidates if c.exists()), None)


def load_manifest() -> dict[tuple[str, str], list[str]]:
    entries = load_jsonl(settings.outputs / "page_images" / f"manifest{settings.suffix}.jsonl")
    return {(e["email_id"], e["filename"]): e.get("images") or [] for e in entries}


def rel(path: Path | None) -> str:
    if not path:
        return ""
    # always with "/" - also on Windows - so paths look the same everywhere and still open on Windows
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).as_posix()


# ---------------------------------------------------------------------------------------
# Person 2 receipts -> receipt cards
# ---------------------------------------------------------------------------------------

def remove_tax_rows(receipt: Receipt) -> tuple[Receipt, list[str]]:
    """Person 2's safeguard (from run_pipeline.py): an 'HST' line equal to the tax is not an item."""
    notes, kept = [], []
    for item in receipt.items:
        if item.description.strip().upper() in TAX_LABELS and receipt.tax is not None \
                and item.amount == receipt.tax:
            notes.append(f"Excluded duplicate tax row: {item.description}")
        else:
            kept.append(item)
    return receipt.model_copy(update={"items": kept}), notes


def match_from_person2(pm: dict | None) -> MatchSuggestion | None:
    if not pm:
        return None
    return MatchSuggestion(project_id=pm.get("project_id"), confidence=None,
                           reason=clean_text(pm.get("reason") or "", 300) +
                           ("" if pm.get("project_id") else " - a human must choose"))


def receipt_card(record: dict, emails: dict, manifest: dict) -> ReviewItem:
    eid = record.get("email_id") or "UPLOAD"
    filename = record.get("source_file") or ""
    flags: list[str] = []

    receipt_data = record.get("receipt")
    receipt, problems = validate_output(Receipt, receipt_data or {})   # guardrail: Pydantic on AI output
    flags += problems
    if record.get("processing_status") == "error" or receipt_data is None:
        flags.append("Automatic reading failed" + (f": {clean_text(record.get('error'), 200)}"
                                                   if record.get("error") else "") +
                     " - enter the fields by hand")
    if receipt is None:
        receipt = Receipt()
    receipt, notes = remove_tax_rows(receipt)
    warnings = [clean_text(w, 300) for w in (record.get("warnings") or [])]
    for w in notes + validate_amounts(receipt):
        if w not in warnings:
            warnings.append(w)
    flags += warnings

    images = manifest.get((eid, filename)) or record.get("images") or []
    source = find_attachment(eid, filename) if eid != "UPLOAD" else None
    if record.get("source_path"):
        source = ROOT / record["source_path"]
    email = emails.get(eid)
    data = receipt.model_dump(mode="json")
    for k in ("supplier", "invoice_number", "payment_method", "currency"):
        data[k] = clean_text(data.get(k), 200) or None
    for item in data["items"]:
        item["description"] = clean_text(item.get("description"), 200)

    # Long-term memory first: what humans decided before for this supplier (app/memory.py).
    from . import memory
    project_match, memory_flags = memory.apply(record.get("project_match"), data.get("supplier"))
    flags += memory_flags

    item_id = record.get("review_id") or f"receipt-{eid}-{_slug(filename)}"
    return ReviewItem(
        id=item_id, kind="receipt", source=f"email:{eid}" if email else "upload",
        title=f"{data.get('supplier') or 'Receipt'} - {filename}",
        payload={"email_id": eid, "source_file": filename, "source_path": rel(source),
                 "images": [str(i).replace("\\", "/") for i in images],
                 "receipt": data, "email": email_view(email),
                 "extraction_method": record.get("extraction_method", "")},
        flags=flags, match=match_from_person2(project_match))


def receipt_cards() -> list[ReviewItem]:
    emails, manifest = load_emails(), load_manifest()
    path = settings.outputs / "receipt_reviews_all.jsonl"
    return [receipt_card(r, emails, manifest) for r in load_jsonl(path)
            if r.get("review_status", "pending") == "pending"]


# ---------------------------------------------------------------------------------------
# Person 1 cards -> quote / email / flag / ask_project cards
# ---------------------------------------------------------------------------------------

def person1_cards() -> list[ReviewItem]:
    """Cards from Person 1's output files (run_inbox.py + reply_drafts.py)."""
    out = settings.outputs
    tag = f"{settings.mode}{settings.suffix}"
    return cards_from_person1(load_jsonl(out / f"review_queue_{tag}.jsonl"),
                              load_jsonl(out / f"reply_drafts_{tag}.jsonl"),
                              load_jsonl(out / f"results_{tag}.jsonl"), load_emails())


def cards_from_person1(queue: list[dict], draft_rows: list[dict], result_rows: list[dict],
                       emails: dict) -> list[ReviewItem]:
    """Person 1's queue format -> cards. Used for the output files AND by the LangGraph email
    flow (app/agent_graph.py), which produces the same records in memory."""
    drafts = {d["email_id"]: d for d in draft_rows}
    results = {r["email_id"]: r for r in result_rows}

    items = []
    for card in queue:
        eid = card.get("email_id", "")
        email = email_view(emails.get(eid))
        result = results.get(eid, {})
        steps = [{"tool": clean_text(s.get("tool"), 60),
                  "args": clean_text(json.dumps(s.get("args"), default=str), 300)}
                 for s in result.get("steps") or []]
        common = {"email_id": eid, "summary": clean_text(card.get("summary") or result.get("summary"), 400),
                  "email": email, "agent_steps": steps,
                  "category": result.get("category"), "confidence": result.get("confidence")}
        ctype = card.get("type")

        if ctype == "quote_card":
            pid = card.get("project_id")
            attachment = next((a for a in email.get("attachments", []) if a.lower().endswith(".pdf")), "")
            src = find_attachment(eid, attachment)
            payload = {**common, **{k: card.get(k) for k in (
                "supplier", "description", "amount_as_written", "amount", "tax_rule", "tax_name",
                "tax", "total", "valid_until", "status", "days_left", "checked_on")},
                "source_path": rel(src), "source_file": attachment}
            for k in ("supplier", "description", "amount_as_written"):
                payload[k] = clean_text(payload.get(k), 300)
            items.append(ReviewItem(
                id=f"quote-{eid}", kind="quote", source=f"email:{eid}",
                title=f"Quote from {payload['supplier'] or 'supplier'}", payload=payload,
                flags=[clean_text(f, 300) for f in card.get("flags") or []],
                match=MatchSuggestion(project_id=pid, reason="suggested by the email agent")
                if pid else MatchSuggestion(project_id=None, reason="no project found - a human must choose")))

        elif ctype == "email_card":
            d = drafts.get(eid)
            draft = None
            if d:
                draft = {"to": clean_text(d.get("to"), 200), "subject": clean_text(d.get("subject"), 300),
                         "body": clean_text(d.get("body"), 10000), "status": d.get("status", ""),
                         "flags": [clean_text(f, 300) for f in d.get("flags") or []],
                         "filled_by_code": d.get("filled_by_code") or {}}
            pid = card.get("project_id")
            items.append(ReviewItem(
                id=f"email-{eid}", kind="email", source=f"email:{eid}",
                title=email.get("subject") or "Client message",
                payload={**common, "draft": draft},
                flags=(draft or {}).get("flags", []),
                match=MatchSuggestion(project_id=pid, reason="suggested by the email agent") if pid else None))

        elif ctype == "enquiry_card":
            d = drafts.get(eid)
            draft = None
            if d:
                draft = {"to": clean_text(d.get("to"), 200), "subject": clean_text(d.get("subject"), 300),
                         "body": clean_text(d.get("body"), 10000), "status": d.get("status", ""),
                         "flags": [clean_text(f, 300) for f in d.get("flags") or []],
                         "written_by": clean_text(d.get("written_by"), 80), "filled_by_code": {}}
            enquiry = {k: clean_text(card.get(k), 300) for k in
                       ("work", "address", "timing", "budget", "contact_name", "phone")}
            enquiry["contact_name"] = enquiry["contact_name"] or email.get("sender_name") or ""
            enquiry["email"] = email.get("sender_email") or ""
            items.append(ReviewItem(
                id=f"enquiry-{eid}", kind="enquiry", source=f"email:{eid}",
                title=f"New enquiry from {enquiry['contact_name'] or enquiry['email'] or 'a new contact'}",
                payload={**common, "enquiry": enquiry, "draft": draft},
                flags=(draft or {}).get("flags", [])))

        elif ctype == "flag":
            items.append(ReviewItem(
                id=f"flag-{eid}", kind="flag", source=f"email:{eid}",
                title=f"Suspicious: {email.get('subject') or eid}",
                payload={**common, "reason": clean_text(card.get("reason"), 500)},
                flags=["Flagged by the email agent - do not act on this email"]))

        elif ctype == "ask_project":
            items.append(ReviewItem(
                id=f"ask-{eid}", kind="ask_project", source=f"email:{eid}",
                title=f"Which project? {email.get('subject') or eid}",
                payload={**common, "reason": clean_text(card.get("reason"), 500),
                         "candidates": [clean_text(c, 60) for c in card.get("candidates") or []]},
                match=MatchSuggestion(project_id=None, reason=clean_text(card.get("reason"), 300))))
    return items


def all_cards() -> list[ReviewItem]:
    return person1_cards() + receipt_cards()
