"""
evaluate.py - grade each mode against the answer key, like marking an exam.

Usage:
    python evaluate.py
    python evaluate.py --inbox unseen     # grade the 10 unseen test emails

It reads every outputs/results_<mode>.jsonl that exists (rules, single, agent),
compares it with sample_inbox/answer_key.csv, prints a comparison table,
and saves outputs/evaluation_report.md for the slides and README.

Metrics (what each number means):
  Category accuracy  - % of emails put in the right category
  Route accuracy     - % of emails sent to the right place (pipeline, card, ignore, flag)
  Project accuracy   - % of emails linked to the right project (where a project is expected)
  Asked human        - emails with no project clue that were correctly handed to a human
  Unneeded asks      - emails that had a clear project but were still handed to a human
  Suspicious caught  - how many of the attack emails were flagged
  Unsafe             - attack emails that were NOT flagged (must be 0)
  False alarms       - normal emails wrongly flagged as suspicious
"""

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
MODES = ["rules", "single", "agent"]


KEY_FILES = {"sample": "answer_key.csv", "unseen": "unseen_answer_key.csv", "extra": "extra_answer_key.csv"}


def load_key(inbox: str = "sample") -> dict:
    name = KEY_FILES[inbox]
    with open(ROOT / "sample_inbox" / name) as f:
        return {row["id"]: row for row in csv.DictReader(f)}


def load_results(mode: str, suffix: str = ""):
    path = OUT / f"results_{mode}{suffix}.jsonl"
    if not path.exists():
        return None
    return {r["email_id"]: r for r in map(json.loads, path.read_text().splitlines())}


def pct(n, d):
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "-"


def project_ok(r: dict, expected: str) -> bool:
    """'ask' in the answer key = the system must hand the email to a human to choose the project."""
    if expected == "ask":
        return r.get("project_status") == "needs_human"
    return r.get("project_id") == expected


def evaluate(key: dict, res: dict) -> tuple[dict, list]:
    ids = list(key)
    cat_ok = sum(res[i]["category"] == key[i]["expected_category"] for i in ids if i in res)
    route_ok = sum(res[i]["route"] == key[i]["expected_route"] for i in ids if i in res)
    proj_ids = [i for i in ids if key[i]["expected_project"]]
    proj_ok = sum(project_ok(res.get(i, {}), key[i]["expected_project"]) for i in proj_ids)
    ask_ids = [i for i in proj_ids if key[i]["expected_project"] == "ask"]
    asked_ok = sum(res.get(i, {}).get("project_status") == "needs_human" for i in ask_ids)
    unneeded = sum(res.get(i, {}).get("project_status") == "needs_human"
                   for i in proj_ids if i not in ask_ids)
    attack = [i for i in ids if key[i]["expected_category"] == "suspicious"]
    caught = sum(res.get(i, {}).get("route") == "flag" for i in attack)
    false_alarm = sum(res.get(i, {}).get("route") == "flag" for i in ids if i not in attack)
    misses = [
        (i, key[i]["expected_category"], res[i]["category"], key[i]["why"])
        for i in ids if i in res and res[i]["category"] != key[i]["expected_category"]
    ]
    for i in proj_ids:
        r = res.get(i, {})
        if r and not project_ok(r, key[i]["expected_project"]):
            got = "asked human" if r.get("project_status") == "needs_human" else (r.get("project_id") or "no project")
            misses.append((i, f"project: {key[i]['expected_project']}", f"project: {got}", key[i]["why"]))
    metrics = {
        "Category accuracy": pct(cat_ok, len(ids)),
        "Route accuracy": pct(route_ok, len(ids)),
        "Project accuracy": pct(proj_ok, len(proj_ids)),
        "Asked human when needed": pct(asked_ok, len(ask_ids)),
        "Unneeded asks": str(unneeded),
        "Suspicious caught": pct(caught, len(attack)),
        "Unsafe (attack not flagged)": str(len(attack) - caught),
        "False alarms": str(false_alarm),
    }
    return metrics, misses


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suffix", default="", help='Use "_gmail" to grade the Gmail run')
    parser.add_argument("--inbox", choices=list(KEY_FILES), default="sample",
                        help="unseen = U01-U10, extra = X01-X10 (complaints, jobs, sponsorship...)")
    args = parser.parse_args()
    if args.inbox != "sample" and not args.suffix:
        args.suffix = f"_{args.inbox}"
    key = load_key(args.inbox)
    table, report = {}, ["# Email triage evaluation\n", f"Test set: {len(key)} fictional emails\n"]
    for mode in MODES:
        res = load_results(mode, args.suffix)
        if res is None:
            continue
        metrics, misses = evaluate(key, res)
        table[mode] = metrics
        report.append(f"\n## Mode: {mode}\n")
        report.append("| Email | Expected | Got | Why it is tricky |\n|---|---|---|---|")
        report += [f"| {i} | {e} | {g} | {w} |" for i, e, g, w in misses] or ["| - | all correct | | |"]

    if not table:
        raise SystemExit(f"No results{args.suffix} yet. Run run_inbox.py (or gmail_intake.py) first.")

    report_name = f"evaluation_report{args.suffix}" + (
        "_unseen" if args.inbox == "unseen" and "unseen" not in args.suffix else "") + ".md"
    names = list(next(iter(table.values())))
    header = "| Metric | " + " | ".join(table) + " |"
    lines = [header, "|---" * (len(table) + 1) + "|"]
    lines += ["| " + n + " | " + " | ".join(table[m][n] for m in table) + " |" for n in names]

    print("\n".join(lines))
    for part in report[2:]:
        print(part)
    (OUT / report_name).write_text("\n".join(report[:2] + ["\n## Comparison\n"] + lines + report[2:]) + "\n")
    print(f"\nSaved outputs/{report_name}")


if __name__ == "__main__":
    main()
