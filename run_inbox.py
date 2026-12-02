"""
run_inbox.py - run one triage mode over every email in the sample inbox.

Usage (from the project folder, with the virtual environment active):
    python run_inbox.py --mode rules     # no AI, no API key needed
    python run_inbox.py --mode single    # one AI call per email (needs API key)
    python run_inbox.py --mode agent     # the Email Triage Agent (needs API key)
    python run_inbox.py --mode agent --only E20   # one email, showing every step
    python run_inbox.py --mode agent --inbox unseen   # the 10 unseen test emails (U01-U10)

What it writes into outputs/:
    results_<mode>.jsonl        one decision per email, incl. its one-line summary (used by evaluate.py)
    review_queue_<mode>.jsonl   cards for the human: email cards, quote cards with clean fields,
                                flags, "choose a project" questions (Inbox / Quotes tabs - Person 4 (Manisha))
    pipeline_<mode>.jsonl       attachments handed to the document pipeline (Person 2)
    summaries_<mode>.md         task #28: every email's one-line summary, grouped by project
    activity_log.csv            one line per decision (draft format - waiting for Person 3's OK)

gmail_intake.py reuses the process() function below for emails read from Gmail.
"""

import argparse
import json
from pathlib import Path

from activity_log import log_activity
from schemas import EmailItem, TriageResult
from tools import REGISTRY
from triage import get_client_and_model, triage_agent, triage_rules, triage_single

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"


INBOX_FILES = {"sample": "emails.json", "unseen": "unseen_emails.json", "extra": "extra_emails.json"}


def load_inbox(name: str = "sample") -> list[EmailItem]:
    raw = json.loads((ROOT / "sample_inbox" / INBOX_FILES[name]).read_text())
    return [EmailItem(**e) for e in raw]


def load_results(mode: str, suffix: str) -> list[TriageResult]:
    path = OUT / f"results_{mode}{suffix}.jsonl"
    if not path.exists():
        return []
    return [TriageResult(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def save_outputs(results: list[TriageResult], mode: str, suffix: str):
    """Write the results file, the human review queue, the pipeline handoff and the summaries."""
    with open(OUT / f"results_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            f.write(r.model_dump_json() + "\n")
    with open(OUT / f"review_queue_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            for a in r.actions:
                if a["type"] in ("quote_card", "email_card", "enquiry_card", "flag", "ask_project"):
                    f.write(json.dumps({**a, "summary": a.get("summary") or r.summary}) + "\n")
    with open(OUT / f"pipeline_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            for a in r.actions:
                if a["type"] == "pipeline":
                    f.write(json.dumps(a) + "\n")

    # Task #28: one readable page with every summary, grouped by project (for the owner / Person 4, Manisha).
    names = {p["id"]: p["name"] for p in REGISTRY}
    groups: dict[str, list[TriageResult]] = {}
    for r in results:
        if r.category == "suspicious":
            key = "Flagged as suspicious - do not act"
        elif r.project_status == "needs_human":
            key = "Waiting for a human to choose the project"
        elif r.project_id:
            key = names.get(r.project_id, r.project_id)
        else:
            key = "Not a project email (newsletters, invitations, other)"
        groups.setdefault(key, []).append(r)
    lines = [f"# Email summaries ({mode})\n", f"{len(results)} emails\n"]
    for key, items in groups.items():
        lines.append(f"\n## {key}\n")
        lines += [f"- **{r.email_id}** ({r.category}): {r.summary}" for r in items]
    (OUT / f"summaries_{mode}{suffix}.md").write_text("\n".join(lines) + "\n")


def process(emails: list[EmailItem], mode: str, suffix: str = "", show_steps: bool = False,
            merge: bool = False, keep_ids: set | None = None):
    """
    Triage every email with the chosen mode, print a table and save the output files.
    merge=True keeps the results saved earlier and adds/replaces only these emails
    (used by gmail_intake.py, which processes only NEW emails).
    keep_ids: when merging, keep only earlier results for these email ids (the emails intake
    remembers), so results of emails no longer in the inbox are not carried along.
    """
    client = model = None
    if mode != "rules" and emails:
        client, model = get_client_and_model()
        print(f"Using model: {model}")

    OUT.mkdir(exist_ok=True)
    results = []
    print(f"\n{'ID':<9}{'CATEGORY':<16}{'ROUTE':<12}{'CONF':<6}PROJECT / REASON")
    print("-" * 94)
    for email in emails:
        try:
            if mode == "rules":
                r = triage_rules(email)
            elif mode == "single":
                r = triage_single(email, client, model)
            else:
                r = triage_agent(email, client, model)
        except Exception as e:
            # One failing email must not stop the whole inbox: send it to a human instead.
            r = TriageResult(email_id=email.id, mode=mode, category="other", confidence=0.0,
                             reason="Error - needs human review",
                             summary=f"{email.sender_name}: {email.subject} (error - please read)",
                             route="none", notes=[f"{type(e).__name__}: {str(e)[:150]}"])
        results.append(r)
        print(f"{r.email_id:<9}{r.category:<16}{r.route:<12}{r.confidence:<6.2f}"
              f"{('ASK HUMAN' if r.project_status == 'needs_human' else r.project_id or '-'):<16}"
              f"{r.reason[:45]}")
        if mode != "rules":
            print(f"   SUMMARY: {r.summary}")
        for a in r.actions:
            if a["type"] == "quote_card":
                print(f"   QUOTE:   {a['supplier']} | amount {a['amount']} + tax {a['tax'] or '-'} "
                      f"= total {a['total']} | valid until {a['valid_until'] or '-'} "
                      f"({a['status']} on {a['checked_on']})")
                for fl in a["flags"]:
                    print(f"            check: {fl}")
        if show_steps and mode == "agent":
            # Show the agent's investigation step by step (great for the demo).
            for i, s in enumerate(r.steps, 1):
                print(f"   step {i}: {s['tool']}({json.dumps(s['args'])}) -> {json.dumps(s['result'])[:120]}")
        for n in r.notes:
            print(f"   NOTE: {n}")
        log_activity(actor=f"{mode} triage", component="intake", action=f"triaged as {r.category}",
                     item_id=r.email_id, project_id=r.project_id or "",
                     details=f"route={r.route}; project_status={r.project_status}; {r.summary}",
                     status="error" if r.reason.startswith("Error") else "ok")

    all_results = results
    if merge:
        new_ids = {r.email_id for r in results}
        all_results = [r for r in load_results(mode, suffix)
                       if r.email_id not in new_ids and (keep_ids is None or r.email_id in keep_ids)] + results
        all_results.sort(key=lambda r: r.email_id)
    save_outputs(all_results, mode, suffix)

    print(f"\nSaved {len(all_results)} results to outputs/results_{mode}{suffix}.jsonl"
          + (f" ({len(results)} new)" if merge else ""))
    print(f"Summaries: outputs/summaries_{mode}{suffix}.md")
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["rules", "single", "agent"], default="rules")
    parser.add_argument("--only", help="Run a single email id, e.g. E20")
    parser.add_argument("--inbox", choices=list(INBOX_FILES), default="sample",
                        help="sample = E01-E20, unseen = U01-U10, extra = X01-X10 (complaints, jobs, sponsorship...)")
    args = parser.parse_args()

    emails = load_inbox(args.inbox)
    if args.only:
        emails = [e for e in emails if e.id == args.only]
    suffix = ("" if args.inbox == "sample" else f"_{args.inbox}") + (f"_{args.only}" if args.only else "")
    process(emails, args.mode, suffix=suffix, show_steps=bool(args.only))
    if not args.only:
        print("Next: python evaluate.py" + ("" if args.inbox == "sample" else f" --inbox {args.inbox}"))


if __name__ == "__main__":
    main()
