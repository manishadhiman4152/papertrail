"""
app/models.py - the shared data shapes the web app works with (Person 4).

LineItem, ExtractedReceipt and MatchSuggestion are the models from the team work plan
("Agree on day one"). ReviewItem is the work-plan model with three fields added that the app
needs to pause and resume each card: id, status and created_at.

Person 2's pipeline returns its own Receipt model (receipt_schema.py). The app keeps that
model as the receipt payload, so nothing in Person 2's code has to change.

PROPOSAL FOR THE TEAM: move these into the shared schemas.py at the project root.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


# ---- from the work plan ---------------------------------------------------------------

class LineItem(BaseModel):
    description: str
    qty: float
    unit_price: float


class ExtractedReceipt(BaseModel):
    vendor: str
    date: date
    invoice_no: str
    items: list[LineItem]
    subtotal: float
    hst: float
    total: float
    payment_type: str
    is_refund: bool


class MatchSuggestion(BaseModel):
    project_id: str | None
    confidence: float | None = None     # None = keyword match (Person 2 gives no score yet)
    reason: str = ""


# ---- the review card -------------------------------------------------------------------

Kind = Literal["receipt", "quote", "email", "payment", "flag", "ask_project"]
Status = Literal["pending", "committed", "discarded"]


class ReviewItem(BaseModel):
    """One card in the review queue. Nothing happens to it until a human clicks."""
    id: str                                   # added: links the card to its paused LangGraph run
    kind: Kind                                # work plan kinds + "flag" and "ask_project" from Person 1
    payload: dict
    flags: list[str] = Field(default_factory=list)
    match: MatchSuggestion | None = None
    status: Status = "pending"                # added
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    source: str = ""                          # "email:E01", "upload", "manual"
    title: str = ""                           # short heading for the card
    outcome: dict | None = None               # what happened after the click


class Decision(BaseModel):
    """What the human clicked. This is the ONLY input that can resume a paused card."""
    action: str
    project_id: str | None = None
    edits: dict = Field(default_factory=dict)  # changed receipt / quote fields
    reply_body: str | None = None              # edited reply draft (email cards)
    closes_quote: str | None = None            # receipt cards: the accepted quote this invoice is for
    confirm_send: bool = False                 # second click: "Yes, send it"
    sender_checked: bool = False               # human ticked "I checked this is really the client"
    reviewer: str = "owner"
