"""
review_projects.py - HUMAN IN THE LOOP: a person chooses the project when the agent could not tell.

Usage (after running the agent):
    python review_projects.py                    # emails from the sample inbox (run_inbox.py --mode agent)
    python review_projects.py --source gmail     # emails from Gmail (gmail_intake.py --mode agent)
    python review_projects.py --list             # show the decisions made so far

What happens:
  For every business email the agent marked "ASK HUMAN", you see the email and the agent's reason,
  then type a number to choose the project. Your choice is saved in
  outputs/human_decisions<suffix>.jsonl, marked as decided by a human, with the time.
  file_documents.py then files those documents into the chosen project's folder.

In the final app (Person 4, Manisha) this becomes a dropdown on the email card. Same idea, nicer screen.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from activity_log import log_activity
from schemas import EmailItem
from tools import REGISTRY

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
SOURCES = {  # source -> (suffix of the results file, where the emails are)
    "sample": ("", ROOT / "sample_inbox" / "emails.json"),
    "unseen": ("_unseen", ROOT / "sample_inbox" / "unseen_emails.json"),
    "gmail": ("_gmail", OUT / "gmail_inbox.json"),
}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=list(SOURCES), default="sample")
    parser.add_argument("--mode", default="agent")
    parser.add_argument("--list", action="store_true", help="Only show the decisions made so far")
    args = parser.parse_args()

    suffix, emails_file = SOURCES[args.source]
    decisions_file = OUT / f"human_decisions{suffix}.jsonl"
    decided = {d["email_id"]: d for d in load_jsonl(decisions_file)}
    names = {p["id"]: p["name"] for p in REGISTRY}

    if args.list:
        if not decided:
            print("No human decisions yet.")
        for d in decided.values():
            print(f"{d['email_id']:<9} -> {names.get(d['project_id'], d['project_id']):<22} "
                  f"decided by {d['decided_by']} at {d['decided_at']}")
        return

    results = load_jsonl(OUT / f"results_{args.mode}{suffix}.jsonl")
    if not results:
        raise SystemExit(f"No results found. Run the agent first (results_{args.mode}{suffix}.jsonl).")
    emails = {e["id"]: EmailItem(**e) for e in json.loads(emails_file.read_text())}

    waiting = [r for r in results if r.get("project_status") == "needs_human"
               and r["email_id"] not in decided]
    if not waiting:
        print("Nothing to decide: every business email has a project.")
        return

    print(f"\n{len(waiting)} email(s) need a human to choose the project.\n")
    for r in waiting:
        e = emails.get(r["email_id"])
        ask = next((a for a in r["actions"] if a["type"] == "ask_project"), {})
        print("=" * 78)
        print(f"{r['email_id']}  |  {r['category'].upper()}")
        if e:
            print(f"From:    {e.sender_name} <{e.sender_email}>")
            print(f"Subject: {e.subject}")
            print(f"Text:    {e.body[:220]}")
            if e.attachments:
                print(f"Files:   {', '.join(a.filename for a in e.attachments)}")
        print(f"Agent:   could not tell the project - {ask.get('reason', 'no project found')}")
        print("\nWhich project?")
        for n, p in enumerate(REGISTRY, 1):
            print(f"  {n}) {p['name']}")
        print("  s) skip for now")

        while True:
            choice = input("Your choice: ").strip().lower()
            if choice == "s":
                print("Skipped - it stays waiting.\n")
                break
            if choice.isdigit() and 1 <= int(choice) <= len(REGISTRY):
                project = REGISTRY[int(choice) - 1]
                record = {"email_id": r["email_id"], "project_id": project["id"],
                          "decided_by": "human", "decided_at": datetime.now().isoformat(timespec="seconds")}
                with open(decisions_file, "a") as f:
                    f.write(json.dumps(record) + "\n")
                log_activity(actor="human", component="review", action="project chosen",
                             item_id=r["email_id"], project_id=project["id"],
                             details="agent could not tell the project; human chose it")
                print(f"Saved: {r['email_id']} -> {project['name']} (decided by a human)\n")
                break
            print(f"Please type a number from 1 to {len(REGISTRY)}, or s.")

    print("Next: python file_documents.py" + (f" --source {args.source}" if args.source != "sample" else ""))


if __name__ == "__main__":
    main()
