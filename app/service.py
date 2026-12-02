"""
app/service.py - the review queue: loads cards, starts their paused LangGraph runs, handles clicks.

The queue index (app_state/queue.db) is only a fast list for the web page. The decision itself
always goes through the LangGraph run of that card (app/graph.py).
"""

import json
import re
import sqlite3
import threading
import uuid
from datetime import date
from pathlib import Path

from . import adapters, ledger
from .config import ROOT, settings
from .graph import get_graph, reset_graph
from .guardrails import GuardrailError, clean_text
from .models import MatchSuggestion, ReviewItem

_lock = threading.Lock()

UPLOAD_TYPES = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


# ---------------------------------------------------------------------------------------
# Queue index
# ---------------------------------------------------------------------------------------

def _db() -> sqlite3.Connection:
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.state_dir / "queue.db")
    conn.execute("CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, kind TEXT, status TEXT, "
                 "created_at TEXT, data TEXT)")
    return conn


def _save(item: ReviewItem) -> None:
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?)",
                     (item.id, item.kind, item.status, item.created_at, item.model_dump_json()))


def get_item(item_id: str) -> ReviewItem | None:
    with _db() as conn:
        row = conn.execute("SELECT data FROM items WHERE id=?", (item_id,)).fetchone()
    return ReviewItem.model_validate_json(row[0]) if row else None


def list_items(kinds: set[str] | None = None, include_done: bool = False) -> list[ReviewItem]:
    with _db() as conn:
        rows = conn.execute("SELECT data FROM items ORDER BY created_at, id").fetchall()
    items = [ReviewItem.model_validate_json(r[0]) for r in rows]
    return [i for i in items if (not kinds or i.kind in kinds)
            and (include_done or i.status == "pending")]


def counts() -> dict:
    with _db() as conn:
        rows = conn.execute("SELECT kind, COUNT(*) FROM items WHERE status='pending' GROUP BY kind").fetchall()
    c = dict(rows)
    return {"receipts": c.get("receipt", 0),
            "inbox": sum(v for k, v in c.items() if k != "receipt")}


def _add(item: ReviewItem) -> ReviewItem:
    """New card: start its LangGraph run (it pauses at human_review) and index it."""
    state = get_graph().start(item)
    item = ReviewItem.model_validate(state["item"])
    _save(item)
    return item


# ---------------------------------------------------------------------------------------
# Sync from Person 1 and Person 2 output files
# ---------------------------------------------------------------------------------------

def sync() -> dict:
    """Load new cards from the output files. Cards already in the queue are left as they are."""
    added, skipped = [], 0
    with _lock:
        with _db() as conn:
            known = {r[0] for r in conn.execute("SELECT id FROM items")}
        for item in adapters.all_cards():
            if item.id in known:
                skipped += 1
                continue
            added.append(_add(item).id)
    return {"added": len(added), "already_in_queue": skipped, "ids": added}


# ---------------------------------------------------------------------------------------
# The human click
# ---------------------------------------------------------------------------------------

def decide(item_id: str, decision: dict) -> ReviewItem:
    with _lock:
        item = get_item(item_id)
        if item is None:
            raise KeyError(item_id)
        if item.status != "pending":
            raise GuardrailError(f"This card is already {item.status}")
        decision = {**decision, "reviewer": settings.reviewer}
        state = get_graph().resume(item_id, decision)
        if state.get("error"):
            raise GuardrailError(state["error"])          # the card stays pending
        item = ReviewItem.model_validate(state["item"])
        _save(item)

        # A receipt was filed: the memory learned something. Refresh the suggestion on waiting
        # receipt cards from the same supplier that have no project yet.
        if item.kind == "receipt" and item.status == "committed":
            from . import memory
            supplier = (item.payload.get("receipt") or {}).get("supplier")
            for other in list_items({"receipt"}):
                o_sup = (other.payload.get("receipt") or {}).get("supplier")
                if memory.supplier_key(o_sup) != memory.supplier_key(supplier) or \
                        (other.match and other.match.project_id):
                    continue
                mem = memory.recall(o_sup)
                if mem and "project_id" in mem:
                    _save(other.model_copy(update={"match": MatchSuggestion(
                        project_id=mem["project_id"], reason=mem["reason"])}))

        # Human chose the project for an email: use it as the default on that email's receipt cards.
        if item.kind == "ask_project" and item.status == "committed":
            pid = item.outcome.get("project_id")
            for other in list_items({"receipt"}):
                if other.payload.get("email_id") == item.payload.get("email_id") and \
                        not (other.match and other.match.project_id):
                    _save(other.model_copy(update={"match": MatchSuggestion(
                        project_id=pid, reason="chosen by a human on the Inbox tab")}))
        return item


# ---------------------------------------------------------------------------------------
# Upload channel (ERP page): file -> page images -> Person 2 extraction -> receipt card
# ---------------------------------------------------------------------------------------

def _extract(image: Path):
    """Person 2's vision extraction. Any failure (no API key, network, bad JSON) returns an error."""
    try:
        from extract_receipt import extract_receipt
        return extract_receipt(image), None
    except SystemExit as e:                     # triage.get_client_and_model() exits if no key
        return None, f"AI not configured ({e})"
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:150]}"


def upload(files: list[tuple[str, bytes]], note: str = "", extractor=None) -> list[ReviewItem]:
    """Batch upload: one receipt card per file. Nothing is filed until a human confirms."""
    from pdf_to_images import to_images           # Person 1
    from project_matching import match_project    # Person 2

    extractor = extractor or _extract
    note = clean_text(note, 300)
    created = []
    for name, content in files:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name or "upload").name)[:80] or "upload"
        ext = Path(safe).suffix.lower()
        if ext not in UPLOAD_TYPES:
            raise GuardrailError(f"{name}: only PDF, JPG, PNG or WEBP files")
        if len(content) > MAX_UPLOAD_BYTES:
            raise GuardrailError(f"{name}: file is larger than 15 MB")
        if ext == ".pdf" and not content.startswith(b"%PDF"):
            raise GuardrailError(f"{name}: this is not a real PDF file")

        upload_id = "UP" + uuid.uuid4().hex[:8].upper()
        folder = settings.uploads_dir / upload_id
        folder.mkdir(parents=True, exist_ok=True)
        src = folder / safe
        src.write_bytes(content)

        record = {"email_id": upload_id, "source_file": safe, "review_status": "pending",
                  "extraction_method": "vision_model", "source_path": str(src),
                  "review_id": f"receipt-{upload_id}-{re.sub(r'[^A-Za-z0-9]+', '-', safe)[:40]}"}
        warnings = []
        try:
            images = to_images(src, folder / "pages")
        except Exception as e:
            images, record["error"] = [], f"could not read the file ({e})"
        record["images"] = [str(p) for p in images]
        if len(images) > 1:
            warnings.append(f"The file has {len(images)} pages; only page 1 was read - check the rest")

        receipt = None
        if images:
            receipt, err = extractor(images[0])
            if err:
                record["error"] = err
        if receipt is not None:
            record["receipt"] = receipt.model_dump(mode="json")
            record["processing_status"] = "ok"
            context = f"{note}\n{safe}\n{receipt.supplier or ''}"
        else:
            record["receipt"] = None
            record["processing_status"] = "error"
            context = f"{note}\n{safe}"
        record["warnings"] = warnings
        record["project_match"] = match_project(context)

        item = adapters.receipt_card(record, {}, {})
        item = item.model_copy(update={"source": "upload",
                                       "payload": {**item.payload, "upload_note": note}})
        with _lock:
            created.append(_add(item))
    return created


# ---------------------------------------------------------------------------------------
# Payments (typed in by a human; still a card that must be confirmed)
# ---------------------------------------------------------------------------------------

def new_payment(project_id: str, amount: str, when: str = "", method: str = "",
                note: str = "", email_id: str = "") -> ReviewItem:
    if project_id and project_id not in ledger.project_ids():
        raise GuardrailError(f"Unknown project '{project_id}'")
    when = when or date.today().isoformat()
    try:
        date.fromisoformat(when)
    except ValueError:
        raise GuardrailError("date must be YYYY-MM-DD")
    item = ReviewItem(
        id=f"payment-{uuid.uuid4().hex[:8]}", kind="payment", source=f"email:{email_id}" if email_id else "manual",
        title=f"Payment received - {ledger.project_name(project_id) if project_id else 'choose project'}",
        payload={"amount": clean_text(amount, 30), "date": when, "method": clean_text(method, 60),
                 "note": clean_text(note, 300), "email_id": email_id},
        match=MatchSuggestion(project_id=project_id or None, reason="entered by a human"))
    with _lock:
        return _add(item)


# ---------------------------------------------------------------------------------------
# Files shown on cards (page images, original documents) - only from allowed folders
# ---------------------------------------------------------------------------------------

def safe_file(path_text: str) -> Path | None:
    if not path_text:
        return None
    p = Path(path_text)
    p = (p if p.is_absolute() else ROOT / p).resolve()
    allowed = [ROOT.resolve(), settings.base.resolve()]
    if not any(p.is_relative_to(a) for a in allowed):
        return None
    if p.suffix.lower() not in UPLOAD_TYPES or not p.exists():
        return None
    return p


def item_file(item_id: str, which: str = "image", index: int = 0) -> Path | None:
    item = get_item(item_id)
    if not item:
        return None
    if which == "source":
        return safe_file(item.payload.get("source_path", ""))
    images = item.payload.get("images") or []
    return safe_file(images[index]) if 0 <= index < len(images) else None


# ---------------------------------------------------------------------------------------
# Reply drafts: fill the money blanks once a human has checked the sender
# ---------------------------------------------------------------------------------------

BLANK_SOURCE = {"contract_total": "contract", "amount_received": "received", "balance_pending": "pending"}


def fill_amounts(item_id: str, body: str, sender_checked: bool) -> dict:
    """Person 1 leaves {contract_total} etc. blank when the sender's address is not on file, so no
    balance goes to a stranger. After the owner confirms it is really the client, code fills them
    from the project records (the same figures as the Dashboard). The AI never writes the numbers."""
    from reply_drafts import money                     # Person 1's money format
    from .guardrails import PLACEHOLDER, UNVERIFIED_SENDER

    item = get_item(item_id)
    if item is None or item.kind != "email":
        raise KeyError(item_id)
    if item.status != "pending":
        raise GuardrailError(f"This card is already {item.status}")
    if any(UNVERIFIED_SENDER in f for f in item.flags) and not sender_checked:
        raise GuardrailError("First tick 'I checked this is really the client'")
    pid = item.match.project_id if item.match else None
    if not pid:
        raise GuardrailError("No project is linked to this email, so there are no figures to fill in")
    body = clean_text(body, 10000)
    blanks = sorted({b.strip("{}") for b in PLACEHOLDER.findall(body)})
    unknown = [b for b in blanks if b not in BLANK_SOURCE]
    if unknown:
        raise GuardrailError(f"Unknown blank(s): {', '.join('{' + u + '}' for u in unknown)} - edit them out")
    row = next(p for p in ledger.project_summaries()["projects"] if p["project_id"] == pid)
    values = {b: money(row[BLANK_SOURCE[b]]) for b in blanks}
    for b, v in values.items():
        body = body.replace("{" + b + "}", v)
    ledger.log("reply amounts filled", {"review_id": item_id, "project": pid, "filled": values,
                                        "sender_checked": sender_checked, "by": settings.reviewer})
    return {"body": body, "values": values, "project_id": pid}


# ---------------------------------------------------------------------------------------
# The email agent as one LangGraph graph (app/agent_graph.py)
# ---------------------------------------------------------------------------------------

EMAIL_SOURCES = {"sample": ROOT / "sample_inbox" / "emails.json",
                 "unseen": ROOT / "sample_inbox" / "unseen_emails.json",
                 "enquiries": ROOT / "sample_inbox" / "enquiry_emails.json",   # demo pack: new leads
                 "gmail": ROOT / "outputs" / "gmail_inbox.json"}


def run_agent(source: str = "sample", email_ids: list[str] | None = None, limit: int = 25,
              progress=None, should_stop=None) -> dict:
    """Run the email graph on emails that have no cards yet. Needs the AI key (Person 1's .env).
    progress(event, info) is called before and after each email; should_stop() is checked between emails."""
    path = EMAIL_SOURCES.get(source)
    if path is None:
        raise GuardrailError(f"Unknown source '{source}'")
    if not path.exists():
        raise GuardrailError(f"{path.name} not found" + (" - run Person 1's gmail_intake.py first"
                                                        if source == "gmail" else ""))
    emails = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    with _db() as conn:
        seen = {json.loads(r[0]).get("source") for r in conn.execute("SELECT data FROM items")}
    g = get_graph()
    todo, skipped = [], 0
    for email in emails:
        if email_ids and email["id"] not in email_ids:
            continue
        if f"email:{email['id']}" in seen or g.email_result(email["id"]):
            skipped += 1
            continue
        todo.append(email)
    todo = todo[:limit]
    done, cards, errors, stopped = [], 0, [], False
    for n, email in enumerate(todo, start=1):
        if should_stop and should_stop():
            stopped = True
            break
        if progress:
            progress("start", {"email_id": email["id"], "subject": clean_text(email.get("subject"), 120),
                               "index": n, "total": len(todo), "skipped": skipped})
        made = 0
        try:
            with _lock:
                for card in g.run_email(email):
                    _save(ReviewItem.model_validate(card))
                    made += 1
            cards += made
            done.append(email["id"])
        except SystemExit as e:                              # no API key in .env
            raise GuardrailError(f"AI not configured ({e})")
        except GuardrailError as e:
            errors.append(f"{email['id']}: {e}")
        except Exception as e:
            errors.append(f"{email['id']}: {type(e).__name__}: {str(e)[:160]}")
        if progress:
            progress("done", {"email_id": email["id"], "index": n, "total": len(todo), "cards": made,
                              "error": errors[-1] if errors and errors[-1].startswith(email["id"]) else None})
    return {"processed": done, "cards": cards, "skipped_already_done": skipped, "errors": errors,
            "stopped": stopped, "total": len(todo)}


# ---- the same run in the background, so the page can show progress ----------------------

_RUN: dict = {"running": False}
_RUN_LOCK = threading.Lock()


def agent_progress() -> dict:
    with _RUN_LOCK:
        return json.loads(json.dumps(_RUN, default=str))


def start_agent_run(source: str = "sample", email_ids: list[str] | None = None, limit: int = 25) -> dict:
    """Start the email agent in the background; poll agent_progress() for where it is."""
    import time
    if source not in EMAIL_SOURCES:
        raise GuardrailError(f"Unknown source '{source}'")
    with _RUN_LOCK:
        if _RUN.get("running"):
            raise GuardrailError("The email agent is already running - wait for it or press Stop.")
        _RUN.clear()
        _RUN.update(running=True, stop_requested=False, source=source, started=time.time(), finished=None,
                    total=None, index=0, current=None, processed=[], cards=0, errors=[], skipped=0,
                    stopped=False, error=None)

    def progress(event, info):
        with _RUN_LOCK:
            if event == "start":
                _RUN.update(total=info["total"], index=info["index"], skipped=info["skipped"],
                            current={"email_id": info["email_id"], "subject": info["subject"],
                                     "since": time.time()})
                print(f"Email agent: {info['index']}/{info['total']} {info['email_id']} - {info['subject']}",
                      flush=True)
            else:
                if info.get("error"):
                    _RUN["errors"].append(info["error"])
                else:
                    _RUN["processed"].append(info["email_id"])
                    _RUN["cards"] += info["cards"]
                print(f"Email agent:   {info['email_id']} done - "
                      + (info["error"] if info.get("error") else f"{info['cards']} card(s)"), flush=True)

    def work():
        try:
            r = run_agent(source, email_ids, limit, progress=progress,
                          should_stop=lambda: _RUN.get("stop_requested"))
            with _RUN_LOCK:
                _RUN.update(skipped=r["skipped_already_done"], stopped=r["stopped"], total=r["total"])
        except GuardrailError as e:
            with _RUN_LOCK:
                _RUN["error"] = str(e)
        except Exception as e:                               # never leave the button spinning
            with _RUN_LOCK:
                _RUN["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        finally:
            with _RUN_LOCK:
                _RUN.update(running=False, current=None, finished=time.time())
            print("Email agent: finished" + (f" ({_RUN['error']})" if _RUN.get("error") else ""), flush=True)

    threading.Thread(target=work, name="email-agent", daemon=True).start()
    return agent_progress()


def stop_agent_run() -> dict:
    with _RUN_LOCK:
        if _RUN.get("running"):
            _RUN["stop_requested"] = True
    return agent_progress()


def email_trace(email_id: str) -> dict | None:
    """What the email graph did for one email: the agent's steps, the result, the code notes."""
    values = get_graph().email_result(email_id)
    if not values:
        return None
    r = values.get("result") or {}
    return {"email_id": email_id, "category": r.get("category"), "route": r.get("route"),
            "project_id": r.get("project_id"), "project_status": r.get("project_status"),
            "summary": r.get("summary"), "notes": r.get("notes") or [],
            "model_calls": values.get("model_calls"), "steps": values.get("steps") or [],
            "cards": [c["id"] for c in values.get("cards") or []],
            "decided": [{"id": x["id"], "status": x["status"]} for x in values.get("reviews") or []]}


# ---------------------------------------------------------------------------------------
# Upgrading saved state from an earlier version of the app
# ---------------------------------------------------------------------------------------

STATE_VERSION = "2"   # 2 = review subgraph inside the card / email graphs (21 Nov 2026)


def upgrade_state() -> int | None:
    """An earlier version saved its paused cards in a different graph shape, so clicks on them
    would fail. Keep the old checkpoint file aside and pause every waiting card again in the new
    graph. Nothing in the ledger, the files or the history of decided cards changes.
    Returns the number of cards moved over, or None when nothing had to be done."""
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    marker = settings.state_dir / "state_version.txt"
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == STATE_VERSION:
        return None
    old = settings.state_dir / "checkpoints.db"
    waiting = list_items() if (settings.state_dir / "queue.db").exists() else []
    moved = None
    if old.exists() or waiting:
        reset_graph()
        for suffix in ("", "-wal", "-shm"):
            f = settings.state_dir / f"checkpoints.db{suffix}"
            if f.exists():
                f.replace(settings.state_dir / f"checkpoints.before-v{STATE_VERSION}.db{suffix}")
        with _lock:
            for item in waiting:
                _add(item)
        moved = len(waiting)
    marker.write_text(STATE_VERSION, encoding="utf-8")
    return moved


# ---------------------------------------------------------------------------------------
# Quotes typed in by hand (phone quote, paper or PDF quote)
# ---------------------------------------------------------------------------------------

def new_quote(fields: dict, file: tuple[str, bytes] | None = None) -> ReviewItem:
    """A quote entered on the Quotes page becomes a quote card that must be confirmed, exactly like
    one found in an email. Person 1's clean_quote() calculates the tax, total and expiry (code)."""
    from datetime import datetime as _dt
    from quotes import clean_quote

    supplier = clean_text(fields.get("supplier"), 120).strip()
    amount = clean_text(fields.get("amount"), 30).strip()
    tax = fields.get("tax") or "plus_tax"
    if tax not in ("plus_tax", "included", "not_stated"):
        raise GuardrailError("Tax must be: plus HST, HST included, or not stated")
    if len(supplier) < 2:
        raise GuardrailError("Enter the supplier")
    if not amount:
        raise GuardrailError("Enter the quoted amount")
    project_id = (fields.get("project_id") or "").strip()
    if project_id and project_id not in ledger.project_ids():
        raise GuardrailError(f"Unknown project '{project_id}'")
    valid_until = (fields.get("valid_until") or "").strip()
    if valid_until:
        try:
            date.fromisoformat(valid_until)
        except ValueError:
            raise GuardrailError("Valid until must be a date (YYYY-MM-DD)")
    description = clean_text(fields.get("description"), 200).strip()
    received = _dt.now().isoformat(timespec="minutes")

    q = clean_quote(supplier, amount, amount, received, tax=tax, valid_until=valid_until,
                    description=description)
    if q.get("amount") is None:
        raise GuardrailError(f"'{amount}' is not an amount")

    qid = "quote-M" + uuid.uuid4().hex[:8].upper()
    payload = {"email_id": "", "summary": f"Quote from {supplier}, entered by hand.", "email": {},
               "agent_steps": [], "source_path": "", "source_file": ""}
    for k in ("supplier", "description", "amount_as_written", "amount", "tax_rule", "tax_name", "tax",
              "total", "valid_until", "status", "days_left", "checked_on"):
        payload[k] = q.get(k)
    if file:
        name, content = file
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name or "quote").name)[:80] or "quote"
        ext = Path(safe).suffix.lower()
        if ext not in UPLOAD_TYPES:
            raise GuardrailError(f"{name}: only PDF, JPG, PNG or WEBP files")
        if len(content) > MAX_UPLOAD_BYTES:
            raise GuardrailError(f"{name}: file is larger than 15 MB")
        if ext == ".pdf" and not content.startswith(b"%PDF"):
            raise GuardrailError(f"{name}: this is not a real PDF file")
        folder = settings.uploads_dir / qid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / safe).write_bytes(content)
        payload["source_path"] = str(folder / safe)
        payload["source_file"] = safe
    item = ReviewItem(
        id=qid, kind="quote", source="manual", title=f"Quote from {supplier}", payload=payload,
        flags=[f for f in (q.get("flags") or []) if "does not appear in the email" not in f],
        match=MatchSuggestion(project_id=project_id or None,
                              reason="chosen when the quote was entered" if project_id else
                              "no project chosen yet - pick one"))
    with _lock:
        return _add(item)
