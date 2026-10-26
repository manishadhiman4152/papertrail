"""
reset_demo.py - undo the human choices and the filing, so the human-in-the-loop demo can be shown again.

Usage:
    python reset_demo.py

It removes ONLY things the demo created:
  - outputs/human_decisions*.jsonl   (the projects a human chose in review_projects.py)
  - Projects/                        (the copies made by file_documents.py, and its log)
  - outputs/gmail_seen_*.json        (intake's list of emails already processed - so they count as new again)
It never touches the emails, the attachments, the code, .env or the Google files.
After a reset, E02 and E06 ask for a human again, and Gmail intake treats every email as new.
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).parent
targets = sorted((ROOT / "outputs").glob("human_decisions*.jsonl")) + \
    sorted((ROOT / "outputs").glob("gmail_seen_*.json"))
projects = ROOT / "Projects"

if not targets and not projects.exists():
    raise SystemExit("Nothing to reset: no human decisions, no Gmail memory and no Projects folder.")

print("This will remove:")
for t in targets:
    print(f"  {t.relative_to(ROOT)}")
if projects.exists():
    print("  Projects/  (all filed copies and filing_log.csv - the originals stay where they are)")

if input("Type yes to reset: ").strip().lower() == "yes":
    for t in targets:
        t.unlink()
    if projects.exists():
        shutil.rmtree(projects)
    print("Reset done. Next: python run_inbox.py --mode agent, then python review_projects.py")
else:
    print("Nothing changed.")
