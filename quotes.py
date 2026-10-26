"""
quotes.py - task #29: turn a quote the AI read into CLEAN fields, using plain code (no AI).

The rule of the whole project: the AI READS, the code CALCULATES and CHECKS.

  The agent copies from the email, exactly as written:
      supplier       "Northline Concrete"
      amount         "$6,800.00"           (text, as written)
      tax            "plus_tax" / "included" / "not_stated"
      valid_until    "2026-10-30" or "November 15, 2026"  (as written, if the email gives a date)
      valid_days     30                     (if the email says "holds for 30 days" instead)

  This file then makes the quote card fields:
      amount         6800.00   (a real number, Decimal - exact money maths)
      tax            884.00    (13% HST, calculated by code, only when the price is "plus tax")
      total          7684.00
      valid_until    2026-10-30 (a real date; "30 days" becomes received date + 30)
      status         valid / expired / no expiry date
      flags          problems a human should look at, e.g. "amount not found in the email text"

Change TAX_RATE if the company is in another region.
For the demo you can fix "today" (so quotes don't expire before the presentation):
add the line  PAPERTRAIL_TODAY=2026-12-02  (presentation day) to the .env file. Every quote card shows the date its
status was checked on ("checked_on"), so nobody is confused about which "today" was used.
"""

import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

TAX_RATE = Decimal("0.13")     # HST in Ontario (the sample company). Change for another region.
TAX_NAME = "HST 13%"
CENT = Decimal("0.01")
DATE_FORMATS = ["%Y-%m-%d", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%d %B %Y", "%d/%m/%Y"]


def today() -> date:
    """Today's date - or the fixed demo date from .env (PAPERTRAIL_TODAY=YYYY-MM-DD)."""
    from dotenv import load_dotenv
    load_dotenv()
    fixed = os.getenv("PAPERTRAIL_TODAY", "").strip()
    try:
        return date.fromisoformat(fixed) if fixed else date.today()
    except ValueError:
        return date.today()


def parse_amount(text: str) -> Decimal | None:
    """'$6,800.00' -> Decimal('6800.00').  '18,900' -> Decimal('18900.00').  'about six' -> None."""
    found = re.search(r"\d[\d,]*(?:\.\d{1,2})?", str(text or ""))
    if not found:
        return None
    try:
        return Decimal(found.group().replace(",", "")).quantize(CENT)
    except InvalidOperation:
        return None


def parse_date(text: str) -> date | None:
    """'2026-10-30' or 'November 15, 2026' -> a real date. Anything else -> None."""
    text = re.sub(r"(\d)(st|nd|rd|th)", r"\1", str(text or "").strip().rstrip("."))
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def amount_in_email(amount: Decimal, email_text: str) -> bool:
    """Safety check: does this number really appear in the email? (catches an AI that invents amounts)"""
    for n in re.findall(r"\d[\d,]*(?:\.\d{1,2})?", email_text):
        try:
            if Decimal(n.replace(",", "")) == amount:
                return True
        except InvalidOperation:
            pass
    return False


def clean_quote(supplier: str, amount: str, email_text: str, received_at: str,
                tax: str = "not_stated", valid_until: str = "", valid_days=None,
                description: str = "") -> dict:
    """Make the clean quote-card fields. Returns a dict; 'flags' lists anything a human must check."""
    flags = []

    # 1. The amount as a real number, and proof that it is in the email.
    value = parse_amount(amount)
    if value is None:
        flags.append("amount not found - a human must type it")
    elif not amount_in_email(value, email_text):
        flags.append(f"amount {value} does not appear in the email text - check it")

    # 2. Tax and total, calculated by code.
    tax = tax if tax in ("plus_tax", "included", "not_stated") else "not_stated"
    tax_amount = total = None
    if value is not None:
        if tax == "plus_tax":
            tax_amount = (value * TAX_RATE).quantize(CENT)
            total = value + tax_amount
        else:
            total = value
            if tax == "not_stated":
                flags.append("email does not say if tax is included - ask the supplier")

    # 3. The expiry date: a written date, or received date + number of days.
    received = parse_date((received_at or "")[:10])
    expiry = parse_date(valid_until) if valid_until else None
    if expiry is None and valid_days not in (None, "", 0):
        try:
            if received:
                expiry = received + timedelta(days=int(valid_days))
        except (TypeError, ValueError):
            pass
    if valid_until and expiry is None and not valid_days:
        flags.append(f"could not read the date '{valid_until}'")

    if expiry is None:
        status, days_left = "no expiry date", None
        flags.append("no expiry date in the email")
    else:
        days_left = (expiry - today()).days
        status = "expired" if days_left < 0 else "valid"
        if status == "expired":
            flags.append(f"quote expired on {expiry}")

    return {
        "supplier": supplier.strip(),
        "description": description.strip(),
        "amount_as_written": amount,
        "amount": str(value) if value is not None else None,
        "tax_rule": tax,
        "tax_name": TAX_NAME if tax == "plus_tax" else None,
        "tax": str(tax_amount) if tax_amount is not None else None,
        "total": str(total) if total is not None else None,
        "valid_until": expiry.isoformat() if expiry else None,
        "status": status,
        "days_left": days_left,
        "checked_on": today().isoformat(),
        "flags": flags,
    }
