"""
app/ledger.py - the commit step and the money figures, filling the gaps in Person 3's starter code.
(Option A: Person 3's files are not changed; this module builds on them.)

What it adds on top of Mandana's sheets.py / file_manager.py / logger.py / summary_engine.py:
  * creates ERP_Data.xlsx with headers if it does not exist (sheets.py expects it to exist)
  * full Expenses columns: invoice no., HST, paid/unpaid status, receipt link (the spec asks for them)
    - the first columns keep Mandana's order (project, vendor, date, total), so rows written by
      Payslip.py / sheets.append_expense still line up
  * append-only: rows are only ever added; the same card or the same invoice is never written twice
  * documents are COPIED (never moved) into Projects/<Project>/Receipts or Quotes, so the originals stay
  * "spent" and "received" come from the real sheet + project_registry.json, not a hard-coded project
  * money is Decimal (exact), never float
Mandana's calculate_project_summary() does the pending / profit maths and her logger.py keeps the
action log - both are used as they are.
"""

import json
import re
import shutil
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import Workbook, load_workbook

import logger as p3_logger                       # Person 3 (Mandana): action log in SQLite
from summary_engine import calculate_project_summary   # Person 3 (Mandana): pending / profit

from .config import ROOT, settings

# First columns = Mandana's order in sheets.py; the rest are the columns the spec asks for.
SHEETS = {
    "Expenses": ["project", "vendor", "date", "total", "invoice_no", "subtotal", "hst", "currency",
                 "payment_status", "is_refund", "category", "receipt_link", "review_id",
                 "approved_by", "logged_at", "quote_ref"],
    "Quotes":   ["supplier", "amount", "valid_until", "project", "description", "tax", "total",
                 "status", "quote_file", "email_id", "review_id", "approved_by", "logged_at",
                 "closed_by_invoice", "closed_at"],
    "Payments": ["project", "amount", "date", "method", "note", "review_id", "approved_by",
                 "logged_at"],
}

CENT = Decimal("0.01")


class LedgerError(ValueError):
    """The commit was refused (e.g. a duplicate). Nothing was written."""


# ---------------------------------------------------------------------------------------
# Projects (humans maintain project_registry.json; the app only reads it)
# ---------------------------------------------------------------------------------------

def load_registry() -> list[dict]:
    return json.loads((ROOT / "project_registry.json").read_text(encoding="utf-8"))


def project_ids() -> set[str]:
    return {p["id"] for p in load_registry()}


def project_name(project_id: str) -> str:
    return next((p["name"] for p in load_registry() if p["id"] == project_id), project_id)


# ---------------------------------------------------------------------------------------
# Workbook helpers
# ---------------------------------------------------------------------------------------

def dec(value) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value).replace(",", "").replace("$", "").strip())
    except InvalidOperation:
        return Decimal("0")


def ensure_workbook() -> Path:
    """Create ERP_Data.xlsx with the three sheets and headers (or add what is missing)."""
    path = settings.workbook
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = load_workbook(path) if path.exists() else Workbook()
    changed = not path.exists()
    if not path.exists() and wb.active.title == "Sheet":
        wb.remove(wb.active)
    for name, header in SHEETS.items():
        if name not in wb.sheetnames:
            wb.create_sheet(name).append(header)
            changed = True
        else:
            ws = wb[name]
            if ws.max_row == 1 and all(c.value is None for c in ws[1]):
                for i, h in enumerate(header, 1):
                    ws.cell(row=1, column=i, value=h)
                changed = True
    if changed:
        wb.save(path)
    return path


def read_rows(sheet: str) -> list[dict]:
    """All rows of a sheet as dicts (column names from SHEETS; rows without headers still work)."""
    path = ensure_workbook()
    wb = load_workbook(path, read_only=True)
    header = SHEETS[sheet]
    rows = []
    for i, values in enumerate(wb[sheet].iter_rows(values_only=True)):
        if i == 0 and values and values[0] == header[0]:
            continue                                   # the header row
        if not values or all(v is None for v in values):
            continue
        rows.append({h: (values[j] if j < len(values) else None) for j, h in enumerate(header)})
    wb.close()
    return rows


def check_writable() -> None:
    """Excel locks the file while it is open (Windows). Check BEFORE copying any document."""
    path = ensure_workbook()
    try:
        with open(path, "a+b"):
            pass
    except PermissionError:
        raise LedgerError(f"{path.name} is open in another program (Excel?). Close it and click again.")


def _append(sheet: str, record: dict) -> None:
    path = ensure_workbook()
    wb = load_workbook(path)
    wb[sheet].append([record.get(h) for h in SHEETS[sheet]])
    try:
        wb.save(path)
    except PermissionError:
        raise LedgerError(f"{path.name} is open in another program (Excel?). Close it and click again.")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def log(action: str, details: dict) -> None:
    """Person 3's action log (logger.py), pointed at this app's database file."""
    p3_logger.DB = str(settings.log_db)
    p3_logger.init_log()
    p3_logger.log_action(action, json.dumps(details, default=str))


def read_log(limit: int = 200) -> list[dict]:
    import sqlite3
    p3_logger.DB = str(settings.log_db)
    p3_logger.init_log()
    with sqlite3.connect(settings.log_db) as conn:
        rows = conn.execute("SELECT id, action, details, created_at FROM action_logs "
                            "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for rid, action, details, created in rows:
        try:
            details = json.loads(details)
        except (TypeError, ValueError):
            pass
        out.append({"id": rid, "action": action, "details": details, "created_at": created})
    return out


# ---------------------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------------------

def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def find_duplicate_expense(review_id: str, vendor, invoice_no) -> str | None:
    """Return a reason if this receipt is already in the ledger, else None."""
    for row in read_rows("Expenses"):
        if row.get("review_id") and row["review_id"] == review_id:
            return "this card was already filed"
        if invoice_no and _norm(row.get("invoice_no")) == _norm(invoice_no) \
                and _norm(row.get("vendor"))[:6] == _norm(vendor)[:6]:
            return f"invoice {invoice_no} from {row.get('vendor')} is already in the ledger ({row.get('date')})"
    return None


# ---------------------------------------------------------------------------------------
# Filing documents (copy, never move or overwrite)
# ---------------------------------------------------------------------------------------

def _safe(text, n: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text or "")).strip("-")[:n] or "unknown"


def file_document(source: Path | None, project_id: str, folder: str, parts: list) -> str:
    """Copy the original into Projects/<Project>/<folder>/ with a clear name. Returns the link."""
    if not source or not Path(source).exists():
        return ""
    project_folder = "Overhead" if project_id == "overhead" else _safe(project_name(project_id), 60)
    target_dir = settings.projects_dir / project_folder / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = "_".join(_safe(p) for p in parts if p) or Path(source).stem
    target = target_dir / f"{stem}{Path(source).suffix.lower()}"
    n = 2
    while target.exists():                                   # never overwrite a filed document
        target = target_dir / f"{stem}_{n}{Path(source).suffix.lower()}"
        n += 1
    shutil.copy2(source, target)
    try:
        return str(target.relative_to(settings.base)).replace("\\", "/")
    except ValueError:
        return str(target)


# ---------------------------------------------------------------------------------------
# Commit functions - each one is called ONLY after a human click (see app/graph.py)
# ---------------------------------------------------------------------------------------

def open_quotes(project_id: str | None = None) -> list[dict]:
    """Accepted quotes not yet closed by an invoice (these count as 'accepted quotes' on the dashboard)."""
    return [{"review_id": r["review_id"], "project": r.get("project"), "supplier": r.get("supplier"),
             "description": r.get("description") or "", "total": str(dec(r.get("total")).quantize(CENT)),
             "valid_until": r.get("valid_until") or ""}
            for r in read_rows("Quotes")
            if r.get("status") == "accepted" and r.get("review_id")
            and (project_id is None or r.get("project") == project_id)]


def check_quote_can_close(quote_ref: str, project_id: str) -> dict:
    q = next((x for x in open_quotes() if x["review_id"] == quote_ref), None)
    if q is None:
        raise LedgerError("That quote is not an open accepted quote (already closed or not accepted)")
    if q["project"] != project_id:
        raise LedgerError(f"That quote belongs to another project ({q['project']})")
    return q


def close_quote(quote_ref: str, invoice_no: str, expense_review_id: str, by: str) -> None:
    """Accepted quote -> 'invoiced' once its invoice is filed. Only the status cells change;
    money rows are never edited."""
    path = ensure_workbook()
    wb = load_workbook(path)
    ws = wb["Quotes"]
    cols = {h: i + 1 for i, h in enumerate(SHEETS["Quotes"])}
    for row in range(2, ws.max_row + 1):
        if ws.cell(row=row, column=cols["review_id"]).value == quote_ref:
            ws.cell(row=row, column=cols["status"], value="invoiced")
            ws.cell(row=row, column=cols["closed_by_invoice"], value=invoice_no or expense_review_id)
            ws.cell(row=row, column=cols["closed_at"], value=_now())
            break
    try:
        wb.save(path)
    except PermissionError:
        raise LedgerError(f"{path.name} is open in another program (Excel?). Close it and click again.")
    log("quote closed by invoice", {"quote": quote_ref, "invoice_no": invoice_no,
                                    "expense": expense_review_id, "by": by})


def commit_expense(review_id: str, project_id: str, receipt: dict, source: Path | None,
                   approved_by: str, category: str = "materials", quote_ref: str | None = None) -> dict:
    vendor = receipt.get("supplier") or "Unknown supplier"
    invoice_no = receipt.get("invoice_number") or ""
    if receipt.get("total") in (None, ""):
        raise LedgerError("The total is missing - enter it before filing")
    dup = find_duplicate_expense(review_id, vendor, invoice_no)
    if dup:
        raise LedgerError(f"Not filed: {dup}")
    quote = check_quote_can_close(quote_ref, project_id) if quote_ref else None   # before writing anything
    check_writable()

    link = file_document(source, project_id, "Receipts",
                         [receipt.get("receipt_date"), vendor, invoice_no])
    row = {
        "project": project_id, "vendor": vendor, "date": receipt.get("receipt_date"),
        "total": float(dec(receipt.get("total")).quantize(CENT)),
        "invoice_no": invoice_no,
        "subtotal": float(dec(receipt.get("subtotal")).quantize(CENT)) if receipt.get("subtotal") not in (None, "") else None,
        "hst": float(dec(receipt.get("tax")).quantize(CENT)) if receipt.get("tax") not in (None, "") else None,
        "currency": receipt.get("currency") or "",
        "payment_status": receipt.get("payment_status") or "",
        "is_refund": bool(receipt.get("is_refund")),
        "category": category, "receipt_link": link, "review_id": review_id,
        "approved_by": approved_by, "logged_at": _now(), "quote_ref": quote_ref or "",
    }
    _append("Expenses", row)
    if quote:
        close_quote(quote_ref, invoice_no, review_id, approved_by)
    log("expense filed", {"review_id": review_id, "project": project_id, "vendor": vendor,
                          "invoice_no": invoice_no, "total": row["total"], "file": link,
                          "approved_by": approved_by})
    return {"sheet": "Expenses", "row": row, "file": link}


def commit_quote(review_id: str, project_id: str, quote: dict, source: Path | None,
                 status: str, approved_by: str) -> dict:
    for row in read_rows("Quotes"):
        if row.get("review_id") == review_id:
            raise LedgerError("Not saved: this quote card was already saved")
    check_writable()
    link = file_document(source, project_id, "Quotes", [quote.get("supplier"), quote.get("email_id")])
    row = {
        "supplier": quote.get("supplier"),
        "amount": float(dec(quote.get("amount")).quantize(CENT)),
        "valid_until": quote.get("valid_until") or "",
        "project": project_id, "description": quote.get("description") or "",
        "tax": float(dec(quote.get("tax")).quantize(CENT)) if quote.get("tax") not in (None, "") else None,
        "total": float(dec(quote.get("total") or quote.get("amount")).quantize(CENT)),
        "status": status, "quote_file": link, "email_id": quote.get("email_id") or "",
        "review_id": review_id, "approved_by": approved_by, "logged_at": _now(),
    }
    _append("Quotes", row)
    log(f"quote {status}", {"review_id": review_id, "project": project_id,
                            "supplier": row["supplier"], "total": row["total"],
                            "approved_by": approved_by})
    return {"sheet": "Quotes", "row": row, "file": link}


def commit_payment(review_id: str, project_id: str, payment: dict, approved_by: str) -> dict:
    for row in read_rows("Payments"):
        if row.get("review_id") == review_id:
            raise LedgerError("Not saved: this payment was already recorded")
    amount = dec(payment.get("amount"))
    if amount <= 0:
        raise LedgerError("Enter the amount received")
    row = {"project": project_id, "amount": float(amount.quantize(CENT)),
           "date": payment.get("date") or datetime.now().date().isoformat(),
           "method": payment.get("method") or "", "note": payment.get("note") or "",
           "review_id": review_id, "approved_by": approved_by, "logged_at": _now()}
    _append("Payments", row)
    log("payment recorded", {"review_id": review_id, "project": project_id,
                             "amount": row["amount"], "approved_by": approved_by})
    return {"sheet": "Payments", "row": row}


# ---------------------------------------------------------------------------------------
# Summary engine (dashboard) - no AI
# ---------------------------------------------------------------------------------------

def project_summaries() -> dict:
    expenses, payments, quotes = read_rows("Expenses"), read_rows("Payments"), read_rows("Quotes")
    projects = []
    totals = {k: Decimal("0") for k in ("contract", "received", "spent", "pending", "profit",
                                        "unpaid_bills", "accepted_quotes")}
    for p in load_registry():
        pid = p["id"]
        spent = sum((-dec(r["total"]) if r.get("is_refund") else dec(r["total"])
                     for r in expenses if r.get("project") == pid), Decimal("0"))
        unpaid = sum((dec(r["total"]) for r in expenses
                      if r.get("project") == pid and r.get("payment_status") == "unpaid"), Decimal("0"))
        received = dec(p["received"]) + sum((dec(r["amount"]) for r in payments
                                             if r.get("project") == pid), Decimal("0"))
        contract = dec(p["contract"])
        summary = calculate_project_summary(contract, received, spent)   # Person 3's formulas
        accepted = sum((dec(r["total"]) for r in quotes
                        if r.get("project") == pid and r.get("status") == "accepted"), Decimal("0"))
        open_quotes = sum(1 for r in quotes if r.get("project") == pid)
        row = {"project_id": pid, "name": p["name"], "client": p["client"],
               "contract": contract, "received": received, "spent": spent,
               "pending": summary["pending"], "profit": summary["profit"],
               "unpaid_bills": unpaid, "accepted_quotes": accepted, "quotes": open_quotes,
               "expense_rows": sum(1 for r in expenses if r.get("project") == pid)}
        projects.append(row)
        for k in totals:
            totals[k] += row[k]
    fmt = lambda d: str(Decimal(d).quantize(CENT))
    for row in projects:
        for k in totals:
            row[k] = fmt(row[k])
    return {"projects": projects, "totals": {k: fmt(v) for k, v in totals.items()},
            "note": "pending = contract - received; profit = received - spent (quotes are never spent)"}


# ---------------------------------------------------------------------------------------
# One project in detail (project page on the Dashboard) - no AI, figures from the sheet
# ---------------------------------------------------------------------------------------

def _pct(part: Decimal, whole: Decimal) -> float | None:
    return None if whole == 0 else float((part / whole * 100).quantize(Decimal("0.1")))


def project_detail(project_id: str) -> dict:
    reg = next((p for p in load_registry() if p["id"] == project_id), None)
    if reg is None:
        raise KeyError(project_id)
    summary = next(p for p in project_summaries()["projects"] if p["project_id"] == project_id)
    fmt = lambda d: str(Decimal(d).quantize(CENT))

    expenses = [r for r in read_rows("Expenses") if r.get("project") == project_id]
    quotes = [r for r in read_rows("Quotes") if r.get("project") == project_id]
    payments = [r for r in read_rows("Payments") if r.get("project") == project_id]
    signed = lambda r: -dec(r["total"]) if r.get("is_refund") else dec(r["total"])

    by_vendor: dict[str, Decimal] = {}
    for r in expenses:
        name = str(r.get("vendor") or "Unknown")
        by_vendor[name] = by_vendor.get(name, Decimal("0")) + signed(r)
    spent, received, contract = dec(summary["spent"]), dec(summary["received"]), dec(summary["contract"])
    vendors = [{"vendor": v, "total": fmt(t), "share": _pct(t, spent)}
               for v, t in sorted(by_vendor.items(), key=lambda kv: -kv[1])]

    hst = sum((dec(r.get("hst")) for r in expenses if not r.get("is_refund")), Decimal("0"))
    accepted = dec(summary["accepted_quotes"])
    unpaid = [r for r in expenses if r.get("payment_status") == "unpaid"]
    clean = lambda rows: [{k: (v if not isinstance(v, (Decimal,)) else fmt(v)) for k, v in r.items()} for r in rows]

    return {
        "project": {"id": project_id, "name": reg["name"], "client": reg["client"],
                    "client_email": reg.get("client_email", ""), "address": reg.get("address", "")},
        "summary": summary,
        "insights": {
            "collected_pct": _pct(received, contract),            # how much of the contract is paid
            "spent_of_contract_pct": _pct(spent, contract),        # costs so far vs the contract
            "spent_of_received_pct": _pct(spent, received),        # costs so far vs money in
            "margin_pct": _pct(received - spent, received),        # profit so far as % of money in
            "hst_paid": fmt(hst),
            "committed_after_quotes": fmt(spent + accepted),       # spent + accepted quotes
            "margin_after_quotes": fmt(contract - spent - accepted) if contract else None,
            "unpaid_count": len(unpaid),
            "receipt_count": len(expenses),
            "last_expense": max((str(r.get("date") or "") for r in expenses), default=""),
            "last_payment": max((str(r.get("date") or "") for r in payments), default=""),
        },
        "by_vendor": vendors,
        "expenses": clean(sorted(expenses, key=lambda r: str(r.get("date") or ""), reverse=True)),
        "unpaid": clean(unpaid),
        "quotes": clean(quotes),
        "payments": clean(sorted(payments, key=lambda r: str(r.get("date") or ""), reverse=True)),
    }


def filed_document(link: str) -> Path | None:
    """A document filed under Projects/ (receipt_link / quote_file). Nothing outside that folder."""
    if not link:
        return None
    p = (settings.base / link).resolve()
    root = settings.projects_dir.resolve()
    return p if p.is_relative_to(root) and p.is_file() else None
