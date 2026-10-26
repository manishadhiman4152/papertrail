"""
schemas.py - the data shapes for Person 1 (Intake and Email Agent).

Think of these as the "official forms" of the system. Every email and every
triage decision must fit one of these forms, and Pydantic checks them
automatically. If the AI returns something that doesn't fit (for example a
category we never defined), the program stops it instead of silently saving
bad data.

When the team agrees on the shared schemas.py, copy these models into it.
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field

# The only categories an email can have. Anything else is rejected.
Category = Literal[
    "receipt",         # proof something was ALREADY paid
    "invoice",         # a bill the company still has to pay
    "quote",           # a supplier offering a price for future work/materials
    "client_message",  # a homeowner writing about their project
    "other",           # newsletters, invitations, not bookkeeping
    "suspicious",      # tries to instruct an AI, skip review, change bank details...
]

# Is the email linked to a project?
#   linked         - the agent found the project
#   needs_human    - a business email, but the agent could not tell the project: a human chooses
#   not_applicable - newsletters, invitations, suspicious emails never get a project
ProjectStatus = Literal["linked", "needs_human", "not_applicable"]

# Where an email ends up for human review.
Route = Literal["pipeline", "quote_card", "email_card", "ignore", "flag", "none"]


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
