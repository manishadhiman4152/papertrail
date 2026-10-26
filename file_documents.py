"""
file_documents.py - STARTER for per-project filing (to be continued by Person 3).

Usage:
    python file_documents.py                  # sample inbox; asks you to confirm each document
    python file_documents.py --yes            # confirm everything at once (demo shortcut, still logged)
    python file_documents.py --source gmail   # use the attachments downloaded from Gmail

What it does (plain code, no AI - filing follows fixed rules):
  1. Reads the agent's decisions (outputs/results_agent*.jsonl) and the human's project choices
     (outputs/human_decisions*.jsonl from review_projects.py).
  2. Asks a human to CONFIRM each document (always-confirm rule).
  3. COPIES each confirmed document into  Projects/<Project>/<Receipts | Invoices | Quotes | Emails>/
     with a clear name:  date_vendor_originalname  (e.g. 2026-10-14_RONA-Waterloo_receipt_R-56204.pdf)
  4. Writes one line per filed document to Projects/filing_log.csv (what, where, who confirmed).

Rules:
  - Copies, never moves or deletes: the original always stays where it was.
  - Suspicious emails are NEVER filed. Newsletters and invitations are not filed.
  - A business email without a project is NOT filed until a human chooses one (review_projects.py).
  - An existing file is never overwritten.

TODO for Person 3: add the Expenses / Quotes row in the Excel ledger for each filed document.
"""

import argparse
import csv
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from activity_log import log_activity
from schemas import EmailItem
from tools import REGISTRY

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
PROJECTS = ROOT / "Projects"
LOG = PROJECTS / "filing_log.csv"
FOLDER_FOR = {"receipt": "Receipts", "invoice": "Invoices", "quote": "Quotes", "client_message": "Emails"}
SOURCES = {  # source -> (results suffix, emails file, attachment folder)
    "sample": ("", ROOT / "sample_inbox" / "emails.json", ROOT / "sample_inbox" / "attachments"),
    "unseen": ("_unseen", ROOT / "sample_inbox" / "unseen_emails.json", ROOT / "sample_inbox" / "attachments"),
    "gmail": ("_gmail", OUT / "gmail_inbox.json", ROOT / "inbox_attachments"),
}


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:40]


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def find_attachment(source: str, folder: Path, email_id: str, filename: str) -> Path | None:
    if source == "gmail":
        path = folder / email_id / re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    else:
        path = folder / filename
    return path if path.exists() else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=list(SOURCES), default="sample")
    parser.add_argument("--mode", default="agent")
    parser.add_argument("--yes", action="store_true", help="Confirm all documents at once")
    args = parser.parse_args()

    suffix, emails_file, attach_dir = SOURCES[args.source]
    results = load_jsonl(OUT / f"results_{args.mode}{suffix}.jsonl")
    if not results:
        raise SystemExit(f"No results found. Run the agent first (results_{args.mode}{suffix}.jsonl).")
    emails = {e["id"]: EmailItem(**e) for e in json.loads(emails_file.read_text())}
    human = {d["email_id"]: d for d in load_jsonl(OUT / f"human_decisions{suffix}.jsonl")}
    names = {p["id"]: p["name"] for p in REGISTRY}

    # Create the folder structure: one folder per project (incl. Overhead) with sub-folders.
    for p in REGISTRY:
        for sub in FOLDER_FOR.values():
            (PROJECTS / p["name"] / sub).mkdir(parents=True, exist_ok=True)
    new_log = not LOG.exists()
    log = open(LOG, "a", newline="")
    writer = csv.writer(log)
    if new_log:
        writer.writerow(["filed_at", "email_id", "category", "project", "decided_by",
                         "confirmed_by", "filed_as", "copied_from"])

    filed, waiting, not_filed = [], [], []
    for r in results:
        eid, cat = r["email_id"], r["category"]
        email = emails.get(eid)
        if cat == "suspicious":
            not_filed.append(f"{eid}: suspicious - never filed")
            continue
        if cat not in FOLDER_FOR or email is None:
            not_filed.append(f"{eid}: {cat} - not a project document")
            continue
        if r.get("project_status") == "linked" and r.get("project_id"):
            project_id, decided_by = r["project_id"], "agent"
        elif eid in human:
            project_id, decided_by = human[eid]["project_id"], "human"
        else:
            waiting.append(f"{eid}: no project yet - run review_projects.py")
            continue

        target = PROJECTS / names.get(project_id, project_id) / FOLDER_FOR[cat]
        date = (email.received_at or "")[:10] or "undated"
        prefix = f"{date}_{slug(email.sender_name)}"

        # What to file: the attachments for receipts/invoices/quotes, the email text otherwise.
        items = []
        if cat != "client_message":
            for a in email.attachments:
                src = find_attachment(args.source, attach_dir, eid, a.filename)
                if src:
                    items.append((src, f"{prefix}_{src.name}"))
                else:
                    not_filed.append(f"{eid}: attachment {a.filename} not found on disk")
        if not items:
            items.append((None, f"{prefix}_{slug(email.subject)}.txt"))

        for src, new_name in items:
            dest = target / new_name
            label = f"{eid} {src.name if src else 'email text'} -> {target.relative_to(ROOT)}/"
            if dest.exists():
                not_filed.append(f"{eid}: {new_name} already filed")
                continue
            if not args.yes:
                if input(f"File {label} ? [y/n] ").strip().lower() != "y":
                    waiting.append(f"{eid}: not confirmed by the human")
                    continue
            if src:
                shutil.copy2(src, dest)
            else:
                dest.write_text(f"From: {email.sender_name} <{email.sender_email}>\n"
                                f"Date: {email.received_at}\nSubject: {email.subject}\n\n{email.body}\n")
            writer.writerow([datetime.now().isoformat(timespec="seconds"), eid, cat,
                             names.get(project_id, project_id), decided_by,
                             "human (bulk --yes)" if args.yes else "human",
                             str(dest.relative_to(ROOT)), str(src.relative_to(ROOT)) if src else "email text"])
            log_activity(actor="human" if not args.yes else "human (bulk --yes)", component="filing",
                         action="filed", item_id=eid, project_id=project_id,
                         details=str(dest.relative_to(ROOT)))
            filed.append(label)
    log.close()

    print(f"\nFiled {len(filed)} document(s):")
    for f in filed:
        print("  " + f)
    if waiting:
        print(f"\nWaiting for a human ({len(waiting)}):")
        for w in waiting:
            print("  " + w)
    if not_filed:
        print(f"\nNot filed ({len(not_filed)}):")
        for n in not_filed:
            print("  " + n)
    print(f"\nOpen the Projects folder to see the result. Log: {LOG.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
