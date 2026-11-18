"""
app/actions.py - what each button does (Person 4).

EXECUTORS is the complete list of things a human click can cause. It is the tool allowlist for
anything that writes: there is no send, forward, delete or pay entry, and tests check that.
Each function runs ONLY from the "commit" step of the LangGraph flow, after a human click.
"""

import json
from datetime import datetime
from pathlib import Path

from receipt_schema import Receipt
from receipt_validation import validate_amounts

from . import ledger
from .config import ROOT, settings
from .guardrails import GuardrailError, validate_output
from .models import Decision, ReviewItem


def _source(item: ReviewItem) -> Path | None:
    sp = item.payload.get("source_path")
    if not sp:
        return None
    p = Path(sp)
    p = p if p.is_absolute() else ROOT / p
    return p if p.exists() else None


def _append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")


# ---- receipts -------------------------------------------------------------------------

def confirm_receipt(item: ReviewItem, d: Decision) -> dict:
    data = {**(item.payload.get("receipt") or {}), **d.edits}
    receipt, problems = validate_output(Receipt, data)
    if receipt is None:
        raise GuardrailError("; ".join(problems))
    warnings = validate_amounts(receipt)
    suggested = item.match.project_id if item.match else None
    category = "overhead" if d.project_id == "overhead" else "materials"
    result = ledger.commit_expense(item.id, d.project_id, receipt.model_dump(mode="json"),
                                   _source(item), d.reviewer, category=category)
    if suggested != d.project_id:
        # A correction: keep it so Person 2's matching memory can learn from it later.
        _append_jsonl(settings.state_dir / "project_corrections.jsonl", {
            "review_id": item.id, "vendor": receipt.supplier, "suggested": suggested,
            "chosen": d.project_id, "decided_by": d.reviewer,
            "decided_at": datetime.now().isoformat(timespec="seconds")})
    return {**result, "warnings_at_approval": warnings, "edited_fields": sorted(d.edits)}


# ---- quotes ---------------------------------------------------------------------------

def _quote(item: ReviewItem, d: Decision, status: str) -> dict:
    q = {**item.payload, **d.edits}
    return ledger.commit_quote(item.id, d.project_id, q, _source(item), status, d.reviewer)


def save_quote(item, d):
    return _quote(item, d, "saved")


def accept_quote(item, d):
    return _quote(item, d, "accepted")


# ---- email cards ----------------------------------------------------------------------

def save_draft(item: ReviewItem, d: Decision) -> dict:
    """Save the reply as a DRAFT. Never sends. Optional: also place it in Gmail > Drafts."""
    draft = item.payload.get("draft") or {}
    email = item.payload.get("email") or {}
    record = {"review_id": item.id, "email_id": item.payload.get("email_id"),
              "to": draft.get("to") or email.get("sender_email"),
              "subject": draft.get("subject") or f"Re: {email.get('subject', '')}",
              "body": d.reply_body if d.reply_body is not None else draft.get("body", ""),
              "approved_by": d.reviewer, "saved_at": datetime.now().isoformat(timespec="seconds")}
    _append_jsonl(settings.state_dir / "approved_drafts.jsonl", record)
    where = "saved in the app (copy it into Gmail to send)"
    if settings.gmail_drafts:
        from .gmail_drafts import create_draft
        try:
            create_draft(record["to"], record["subject"], record["body"])
            where = "saved in Gmail > Drafts (not sent)"
        except Exception as e:                                   # Gmail problems never lose the draft
            where = f"saved in the app; Gmail draft failed: {type(e).__name__}"
    ledger.log("reply draft saved", {"review_id": item.id, "to": record["to"], "where": where,
                                     "approved_by": d.reviewer})
    return {"draft": record, "where": where}


# ---- ask-project cards ----------------------------------------------------------------

def assign_project(item: ReviewItem, d: Decision) -> dict:
    """Same record format as Person 1's review_projects.py (human_decisions<suffix>.jsonl)."""
    record = {"email_id": item.payload.get("email_id"), "project_id": d.project_id,
              "decided_by": d.reviewer, "decided_at": datetime.now().isoformat(timespec="seconds")}
    _append_jsonl(settings.outputs / f"human_decisions{settings.suffix}.jsonl", record)
    ledger.log("project chosen", {"review_id": item.id, **record})
    return {"decision": record}


# ---- payments -------------------------------------------------------------------------

def confirm_payment(item: ReviewItem, d: Decision) -> dict:
    payment = {**item.payload, **d.edits}
    return ledger.commit_payment(item.id, d.project_id, payment, d.reviewer)


# ---- discard / dismiss: nothing is written to the ledger, only the log ----------------

def discard(item: ReviewItem, d: Decision) -> dict:
    ledger.log(f"{item.kind} {d.action}ed", {"review_id": item.id, "by": d.reviewer})
    return {"note": "nothing was filed"}


EXECUTORS = {
    ("receipt", "confirm"): confirm_receipt,
    ("receipt", "discard"): discard,
    ("quote", "save"): save_quote,
    ("quote", "accept"): accept_quote,
    ("quote", "discard"): discard,
    ("email", "save_draft"): save_draft,
    ("email", "dismiss"): discard,
    ("flag", "dismiss"): discard,
    ("ask_project", "assign"): assign_project,
    ("ask_project", "dismiss"): discard,
    ("payment", "confirm"): confirm_payment,
    ("payment", "discard"): discard,
}

COMMITTING = {("receipt", "confirm"), ("quote", "save"), ("quote", "accept"),
              ("email", "save_draft"), ("ask_project", "assign"), ("payment", "confirm")}


def run(item: ReviewItem, d: Decision) -> tuple[str, dict]:
    """Run one allowed action. Returns (new status, outcome)."""
    fn = EXECUTORS.get((item.kind, d.action))
    if fn is None:
        raise GuardrailError(f"No action '{d.action}' for {item.kind} cards")
    outcome = fn(item, d)
    status = "committed" if (item.kind, d.action) in COMMITTING else "discarded"
    return status, {"action": d.action, "by": d.reviewer, "project_id": d.project_id,
                    "at": datetime.now().isoformat(timespec="seconds"), **outcome}
