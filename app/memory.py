"""
app/memory.py - long-term memory for project matching: learn from what humans decided (Person 4, Manisha).

Every receipt a human files is a decision "this supplier -> this project", and when the human
changed the suggested project it is also a correction (app_state/project_corrections.jsonl).
Before Person 2's keyword matching runs, the app asks this memory first:

  * the supplier was always filed under ONE project  -> suggest that project, and say why
    ("Learned: RONA was filed under Tania Basement Unit 3 times, 1 of them a correction")
  * the supplier went to SEVERAL projects (e.g. Home Depot for every job) -> no guess; keyword
    matching decides and the card shows the history so the human can judge
  * never seen before -> keyword matching as before

It is still only a suggestion: a human confirms every filing. No AI, no embeddings - a count.
"""

import json
import re
from collections import Counter

from . import ledger
from .config import settings
from .guardrails import clean_text


def supplier_key(name) -> str:
    """'THE HOME DEPOT #7032' and 'Home Depot' are the same supplier."""
    text = re.sub(r"#?\d+", " ", str(name or "").lower())
    words = [w for w in re.findall(r"[a-z]+", text) if w not in {"the", "inc", "ltd", "co", "corp", "store"}]
    return " ".join(words)[:40]


def _corrections() -> list[dict]:
    path = settings.state_dir / "project_corrections.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def history(supplier) -> dict:
    """What humans decided before for this supplier: {project_id: count} and corrections count."""
    key = supplier_key(supplier)
    if not key:
        return {"filed": Counter(), "corrected": Counter()}
    filed = Counter(r["project"] for r in ledger.read_rows("Expenses")
                    if r.get("project") and supplier_key(r.get("vendor")) == key)
    corrected = Counter(c["chosen"] for c in _corrections()
                        if c.get("chosen") and supplier_key(c.get("vendor")) == key)
    return {"filed": filed, "corrected": corrected}


def recall(supplier) -> dict | None:
    """Memory first. Returns {"project_id", "reason"} when the past is clear, a {"note"} when it
    is mixed, or None when this supplier was never filed by a human."""
    h = history(supplier)
    filed, corrected = h["filed"], h["corrected"]
    if not filed:
        return None
    name = clean_text(supplier, 60)
    if len(filed) == 1:
        pid, n = next(iter(filed.items()))
        c = corrected.get(pid, 0)
        reason = (f"Learned from past decisions: {name} was filed under {ledger.project_name(pid)} "
                  f"{n} time{'s' if n > 1 else ''}" + (f", {c} of them a correction by a human" if c else ""))
        return {"project_id": pid, "reason": reason}
    spread = ", ".join(f"{ledger.project_name(p)} x{n}" for p, n in filed.most_common())
    return {"note": f"Past filings for {name} went to several projects ({spread}) - check the project"}


def apply(match: dict | None, supplier) -> tuple[dict | None, list[str]]:
    """Put memory in front of a Person 2 project_match. Returns (match, flags)."""
    mem = recall(supplier)
    if mem is None:
        return match, []
    if "note" in mem:
        return match, [mem["note"]]
    keyword = (match or {}).get("project_id")
    if keyword and keyword != mem["project_id"]:
        return match, [f"The document mentions {ledger.project_name(keyword)}, but past filings for this "
                       f"supplier went to {ledger.project_name(mem['project_id'])} - check the project"]
    return {"project_id": mem["project_id"], "project_status": "linked", "reason": mem["reason"],
            "candidates": (match or {}).get("candidates", []), "source": "memory"}, []
