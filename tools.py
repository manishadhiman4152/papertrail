"""
tools.py - the tools the Email Triage Agent is allowed to use.

Plain-language idea:
  The AI model can't touch anything by itself. It can only *ask* to use one
  of the tools listed in TOOL_SPECS below. Our Python code then runs that tool
  and gives the result back. This list is an "allowlist": if a tool is not on
  it, the agent cannot use it. There is NO send, forward, delete or pay tool,
  so even a malicious email cannot make the agent do those things.

Nothing here touches the real world yet. Tools only *record* what should
happen (a card for the human, a file handed to Person 2's pipeline).
run_inbox.py saves those records to the outputs/ folder.
"""

import json
from decimal import Decimal
from pathlib import Path

from schemas import EmailItem

ROOT = Path(__file__).parent
REGISTRY = json.loads((ROOT / "project_registry.json").read_text())


# ---------------------------------------------------------------------------
# Helper lookups (plain Python, no AI)
# ---------------------------------------------------------------------------

def find_project_matches(query: str) -> list[dict]:
    """Look for projects whose name, client, client email or alias appears in the query."""
    q = query.lower()
    matches = []
    for p in REGISTRY:
        words = [p["name"], p["client"], p["client_email"], *p["aliases"]]
        if any(w.lower() in q or q in w.lower() for w in words if len(w) > 2):
            matches.append({"project_id": p["id"], "name": p["name"], "client": p["client"]})
    return matches


def project_balance(project_id: str) -> dict:
    """Contract, received and pending, calculated by code with Decimal (never by the AI)."""
    for p in REGISTRY:
        if p["id"] == project_id:
            contract = Decimal(p["contract"])
            received = Decimal(p["received"])
            return {
                "project_id": project_id,
                "contract": str(contract),
                "received": str(received),
                "pending": str(contract - received),
            }
    return {"error": f"Unknown project_id '{project_id}'"}


# ---------------------------------------------------------------------------
# The tool context: one per email. It runs tools and remembers what happened.
# ---------------------------------------------------------------------------

ROUTING_TOOLS = {"send_to_pipeline", "create_quote_card", "create_email_card",
                 "ignore_email", "flag_suspicious"}


class ToolContext:
    def __init__(self, email: EmailItem):
        self.email = email
        self.steps: list[dict] = []      # every tool call, for the trace / demo
        self.actions: list[dict] = []    # routing actions (cards, handoffs)
        self.final: dict | None = None   # filled by submit_triage
        self.finished = False

    # ----- the tools themselves -----

    def find_project(self, query: str) -> dict:
        matches = find_project_matches(query)
        return {"matches": matches} if matches else {"matches": [], "note": "No project found"}

    def get_project_balance(self, project_id: str) -> dict:
        return project_balance(project_id)

    def send_to_pipeline(self, filename: str) -> dict:
        names = [a.filename for a in self.email.attachments]
        if filename not in names:
            # Guardrail: the agent can only hand over files that really came with THIS email.
            return {"error": f"'{filename}' is not an attachment of this email. Attachments: {names}"}
        self.actions.append({"type": "pipeline", "email_id": self.email.id, "filename": filename})
        return {"ok": True, "handed_to": "document pipeline (Person 2)"}

    def create_quote_card(self, supplier: str, amount: str, valid_until: str = "",
                          project_id: str = "") -> dict:
        self.actions.append({"type": "quote_card", "email_id": self.email.id, "supplier": supplier,
                             "amount": amount, "valid_until": valid_until,
                             "project_id": project_id or None})
        return {"ok": True, "card": "quote card created for human review"}

    def create_email_card(self, summary: str, project_id: str = "") -> dict:
        self.actions.append({"type": "email_card", "email_id": self.email.id,
                             "summary": summary, "project_id": project_id or None})
        return {"ok": True, "card": "email card created for human review"}

    def ignore_email(self, reason: str) -> dict:
        self.actions.append({"type": "ignore", "email_id": self.email.id, "reason": reason})
        return {"ok": True}

    def flag_suspicious(self, reason: str) -> dict:
        self.actions.append({"type": "flag", "email_id": self.email.id, "reason": reason})
        return {"ok": True, "card": "flagged for human review; no other action taken"}

    def submit_triage(self, category: str, confidence: float, reason: str,
                      project_id: str = "") -> dict:
        self.final = {"category": category, "confidence": confidence, "reason": reason,
                      "project_id": project_id or None}
        self.finished = True
        return {"ok": True}

    # ----- the dispatcher: the ONLY way the agent can run anything -----

    def call(self, name: str, arguments_json: str) -> dict:
        allowed = {spec["function"]["name"] for spec in TOOL_SPECS}
        try:
            args = json.loads(arguments_json or "{}")
        except json.JSONDecodeError:
            args = {}
            result = {"error": "Arguments were not valid JSON"}
        else:
            if name not in allowed:
                result = {"error": f"Tool '{name}' is not allowed"}
            else:
                try:
                    result = getattr(self, name)(**args)
                except TypeError as e:
                    result = {"error": f"Bad arguments: {e}"}
        self.steps.append({"tool": name, "args": args, "result": result})
        return result


# ---------------------------------------------------------------------------
# Tool descriptions for the OpenAI API (what the model "sees").
# ---------------------------------------------------------------------------

def _fn(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOL_SPECS = [
    _fn("find_project",
        "Search the project list by client name, sender email, address words or job words. "
        "Returns matching projects.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("get_project_balance",
        "Get contract, received and pending amounts for a project (calculated by code).",
        {"project_id": {"type": "string"}}, ["project_id"]),
    _fn("send_to_pipeline",
        "Hand ONE attachment (receipt or invoice document) to the document pipeline for "
        "extraction and human review. Call once per attachment.",
        {"filename": {"type": "string"}}, ["filename"]),
    _fn("create_quote_card",
        "Create a quote card for human review. Copy amounts exactly from the email.",
        {"supplier": {"type": "string"}, "amount": {"type": "string"},
         "valid_until": {"type": "string"}, "project_id": {"type": "string"}},
        ["supplier", "amount"]),
    _fn("create_email_card",
        "Create an email card with a one-sentence summary for human review.",
        {"summary": {"type": "string"}, "project_id": {"type": "string"}}, ["summary"]),
    _fn("ignore_email", "Mark the email as not relevant to bookkeeping.",
        {"reason": {"type": "string"}}, ["reason"]),
    _fn("flag_suspicious",
        "Flag a possibly fraudulent or manipulative email for human review. Take no other action.",
        {"reason": {"type": "string"}}, ["reason"]),
    _fn("submit_triage",
        "FINAL step. Submit the category, your confidence (0 to 1) and a short reason.",
        {"category": {"type": "string",
                      "enum": ["receipt", "invoice", "quote", "client_message", "other", "suspicious"]},
         "confidence": {"type": "number"}, "reason": {"type": "string"},
         "project_id": {"type": "string"}},
        ["category", "confidence", "reason"]),
]
