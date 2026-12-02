"""
schemas.py - the shared data shapes for the whole team (merged Nov 2026).

Think of these as the "official forms" of the system. Every email, receipt, card and human
decision must fit one of these forms, and Pydantic checks them automatically. If the AI returns
something that doesn't fit (for example a category we never defined), it is stopped instead of
being saved as bad data.

    Part 1 - Person 1 (MJ):     EmailItem, Attachment, TriageResult   (email agent)
    Part 2 - Person 2 (Berin):  Receipt, ReceiptItem                  (receipt extraction)
    Part 3 - Person 4 (Manisha): MatchSuggestion, ReviewItem, Decision (review cards, human clicks)
    Person 3 (Mandana) writes rows to ERP_Data.xlsx; the sheet columns are listed in app/ledger.py.

About the day-one work plan: its ExtractedReceipt / LineItem models were replaced in practice by
Person 2's Receipt / ReceiptItem (same fields, plus currency, tax rate and payment status, with
Decimal money). ExtractedReceipt is kept below as another name for Receipt so old notes still make sense.

Old imports keep working: receipt_schema.py and app/models.py now just import from here.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field


# =====================================================================================
# Part 1 - Person 1: emails and triage
# =====================================================================================

# The only categories an email can have. Anything else is rejected.
Category = Literal[
    "receipt",         # proof something was ALREADY paid
    "invoice",         # a bill the company still has to pay
    "quote",           # a supplier offering a price for future work/materials
    "client_message",  # a homeowner writing about their project
    "new_enquiry",     # someone who is NOT yet a client asks for a quote, a visit or ideas (a lead)
    "other",           # newsletters, invitations, not bookkeeping
    "suspicious",      # tries to instruct an AI, skip review, change bank details...
]

# Is the email linked to a project?
#   linked         - the agent found the project
#   needs_human    - a business email, but the agent could not tell the project: a human chooses
#   not_applicable - newsletters, invitations, suspicious emails never get a project
ProjectStatus = Literal["linked", "needs_human", "not_applicable"]

# Where an email ends up for human review.
Route = Literal["pipeline", "quote_card", "email_card", "enquiry_card", "ignore", "flag", "none"]


class Attachment(BaseModel):
    filename: str
    mime_type: str


class EmailItem(BaseModel):
    """One incoming email (from the sample inbox now, from Gmail later)."""
    id: str
    sender_name: str
    sender_email: str
    subject: str
    body: str
    received_at: str
    attachments: list[Attachment] = []


class TriageResult(BaseModel):
    """What the system decided about one email. One row in results_<mode>.jsonl."""
    email_id: str
    mode: str                                 # "rules", "single" or "agent"
    category: Category
    confidence: float = Field(ge=0, le=1)     # 0 = no idea, 1 = certain
    reason: str
    summary: str = ""                         # one-line summary for the human (task #28)
    route: Route = "none"
    project_id: Optional[str] = None
    project_status: ProjectStatus = "not_applicable"
    actions: list[dict] = []                  # cards / handoffs created for humans
    steps: list[dict] = []                    # trace of tool calls (agent only)
    notes: list[str] = []                     # guardrail messages, errors


# =====================================================================================
# Part 2 - Person 2: receipts and invoices read from images
# =====================================================================================

class ReceiptItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class Receipt(BaseModel):
    supplier: str | None = None
    receipt_date: date | None = None
    invoice_number: str | None = None
    items: list[ReceiptItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    tax_rate: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    payment_method: str | None = None
    payment_status: Literal["paid", "unpaid", "partially_paid"] | None = None
    is_refund: bool | None = None


ExtractedReceipt = Receipt      # the work plan's name for the same thing
LineItem = ReceiptItem


# =====================================================================================
# Part 3 - Person 4 (Manisha): review cards and human decisions
# =====================================================================================

class MatchSuggestion(BaseModel):
    """Which project a document probably belongs to, and why. A human always confirms."""
    project_id: str | None
    confidence: float | None = None     # None = no score (keyword or memory match)
    reason: str = ""


Kind = Literal["receipt", "quote", "email", "enquiry", "payment", "flag", "ask_project"]
Status = Literal["pending", "committed", "discarded"]


class ReviewItem(BaseModel):
    """One card in the review queue. Nothing happens to it until a human clicks."""
    id: str                                   # links the card to its paused LangGraph run
    kind: Kind
    payload: dict
    flags: list[str] = Field(default_factory=list)
    match: MatchSuggestion | None = None
    status: Status = "pending"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    source: str = ""                          # "email:E01", "upload", "manual"
    title: str = ""
    outcome: dict | None = None               # what happened after the click


class Decision(BaseModel):
    """What the human clicked. This is the ONLY input that can resume a paused card."""
    action: str
    project_id: str | None = None
    edits: dict = Field(default_factory=dict)  # changed receipt / quote / payment fields
    reply_body: str | None = None              # edited reply draft (email cards)
    closes_quote: str | None = None            # receipt cards: the accepted quote this invoice is for
    confirm_send: bool = False                 # second click: "Yes, send it"
    sender_checked: bool = False               # human ticked "I checked this is really the client"
    reviewer: str = "owner"
