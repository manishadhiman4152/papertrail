"""
app/projects.py - add a project from the web app (Person 4, Manisha).

The form checks every field, then writes project_registry.json (the file the whole team's code
reads) and refreshes the project list that Person 1's email agent, Person 2's matching and the reply
drafts share in memory, so the new project works at once, without a restart.
The file is written safely: to a temporary file first, then swapped in, so it is never half-written.
"""

import json
import os
import re
import tempfile
from decimal import Decimal, InvalidOperation

from . import ledger
from .config import settings, use_registry
from .guardrails import GuardrailError, clean_text

EMAIL_RE = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[A-Za-z]{2,}")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _amount(value, field: str) -> str:
    try:
        d = Decimal(str(value or "0").replace(",", "").replace("$", "").strip() or "0")
    except InvalidOperation:
        raise GuardrailError(f"{field}: '{value}' is not an amount")
    if not d.is_finite() or d < 0:
        raise GuardrailError(f"{field} must be zero or more")
    if d > Decimal("100000000"):
        raise GuardrailError(f"{field} looks wrong ({d})")
    return str(d.quantize(Decimal("0.01")))


def check_project(data: dict, existing: list[dict]) -> dict:
    """Validate the form. Returns the registry entry, or raises GuardrailError with a clear reason."""
    name = clean_text(data.get("name"), 80).strip()
    client = clean_text(data.get("client"), 80).strip()
    email = clean_text(data.get("client_email"), 120).strip().lower()
    if len(name) < 3:
        raise GuardrailError("Give the project a name (at least 3 characters)")
    if not client:
        raise GuardrailError("Enter the client's name")
    if not EMAIL_RE.fullmatch(email):
        raise GuardrailError("Enter the client's email address (replies are only ever sent to it)")
    pid = _slug(clean_text(data.get("id"), 40) or name)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", pid or ""):
        raise GuardrailError("The short id may only use lowercase letters, digits and dashes")
    if pid == "overhead" or any(p["id"] == pid for p in existing):
        raise GuardrailError(f"A project with the id '{pid}' already exists - choose another")
    if any(p["name"].lower() == name.lower() for p in existing):
        raise GuardrailError(f"A project called '{name}' already exists")
    raw = data.get("aliases") or []
    if isinstance(raw, str):
        raw = raw.split(",")
    aliases = []
    for a in raw:
        a = clean_text(a, 40).strip().lower()
        if a and a not in aliases:
            aliases.append(a)
    if not aliases:
        aliases = [w for w in re.findall(r"[a-z]{4,}", f"{client} {name}".lower())][:3]
    clash = [(a, p["name"]) for a in aliases for p in existing if a in [x.lower() for x in p["aliases"]]]
    if clash:
        a, other = clash[0]
        raise GuardrailError(f"The word '{a}' already points to {other}. Use words only this job has, "
                             "or matching could file receipts to the wrong project")
    contract = _amount(data.get("contract"), "Contract")
    received = _amount(data.get("received"), "Already received")
    if Decimal(received) > Decimal(contract) and Decimal(contract) > 0:
        raise GuardrailError("Already received is more than the contract - check the amounts")
    return {"id": pid, "name": name, "client": client, "client_email": email,
            "aliases": aliases, "contract": contract, "received": received}


def _write_registry(projects: list[dict]) -> None:
    target = settings.registry_file
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".registry-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(projects, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def add_project(data: dict) -> dict:
    existing = ledger.load_registry()
    project = check_project(data, existing)
    # keep Overhead last, as in the team's file
    overhead = [p for p in existing if p["id"] == "overhead"]
    others = [p for p in existing if p["id"] != "overhead"]
    _write_registry(others + [project] + overhead)
    use_registry(settings.registry_file)           # the list Person 1's and Person 2's code share
    ledger.log("project added", {"project": project["id"], "name": project["name"],
                                 "contract": project["contract"], "by": settings.reviewer})
    return project
