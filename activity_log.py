"""
activity_log.py - task #33: one shared activity log for the whole system (DRAFT columns).

Every important step writes ONE line to outputs/activity_log.csv:
the agent's decision, a human choosing a project, a document being filed...
Like an HR case log: who did what, to which item, when, and with what result.

Columns (proposed by Person 1 - waiting for Person 3's OK; change them HERE only):
    timestamp   when it happened (2026-10-25T14:03:11)
    actor       who did it: "agent triage", "human", "rules triage", "filing"...
    component   which part of the system: intake / pipeline / review / filing / ledger / app
    action      what happened: "triaged as quote", "project chosen", "filed"...
    item_id     which email or document (E09, U03, G-1a2b3c4d...)
    project_id  which project, if any (osei-two-unit, overhead...)
    details     short extra information (route, summary, file name...)
    status      ok / error / waiting

The log is append-only: lines are only ever added, never changed or deleted.
It lives in outputs/ (not uploaded to GitHub) because it describes demo runs.
"""

import csv
from datetime import datetime
from pathlib import Path

LOG_FILE = Path(__file__).parent / "outputs" / "activity_log.csv"
COLUMNS = ["timestamp", "actor", "component", "action", "item_id", "project_id", "details", "status"]


def log_activity(actor: str, component: str, action: str, item_id: str = "",
                 project_id: str = "", details: str = "", status: str = "ok") -> None:
    """Add one line to the activity log (creates the file with a header the first time)."""
    LOG_FILE.parent.mkdir(exist_ok=True)
    new_file = not LOG_FILE.exists()
    with open(LOG_FILE, "a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(COLUMNS)
        writer.writerow([datetime.now().isoformat(timespec="seconds"), actor, component, action,
                         item_id, project_id, details[:300], status])
