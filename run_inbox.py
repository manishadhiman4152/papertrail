"""
run_inbox.py - run one triage mode over every email in the sample inbox.

Usage (from the project folder, with the virtual environment active):
    python run_inbox.py --mode rules     # no AI, no API key needed
    python run_inbox.py --mode single    # one AI call per email (needs API key)
    python run_inbox.py --mode agent     # the Email Triage Agent (needs API key)
    python run_inbox.py --mode agent --only E20   # one email, showing every step

What it writes into outputs/:
    results_<mode>.jsonl        one decision per email (used by evaluate.py)
    review_queue_<mode>.jsonl   cards for the human (Inbox / Quotes tabs - Person 4)
    pipeline_<mode>.jsonl       attachments handed to the document pipeline (Person 2)

gmail_intake.py reuses the process() function below for emails read from Gmail.
"""

import argparse
import json
from pathlib import Path

from schemas import EmailItem, TriageResult
from triage import get_client_and_model, triage_agent, triage_rules, triage_single

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"


def load_inbox() -> list[EmailItem]:
    raw = json.loads((ROOT / "sample_inbox" / "emails.json").read_text())
    return [EmailItem(**e) for e in raw]


def process(emails: list[EmailItem], mode: str, suffix: str = "", show_steps: bool = False):
    """Triage every email with the chosen mode, print a table and save the output files."""
    client = model = None
    if mode != "rules":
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
                             reason="Error - needs human review", route="none",
                             notes=[f"{type(e).__name__}: {str(e)[:150]}"])
        results.append(r)
        print(f"{r.email_id:<9}{r.category:<16}{r.route:<12}{r.confidence:<6.2f}"
              f"{(r.project_id or '-'):<16}{r.reason[:45]}")
        if show_steps and mode == "agent":
            # Show the agent's investigation step by step (great for the demo).
            for i, s in enumerate(r.steps, 1):
                print(f"   step {i}: {s['tool']}({json.dumps(s['args'])}) -> {json.dumps(s['result'])[:120]}")
        for n in r.notes:
            print(f"   NOTE: {n}")

    with open(OUT / f"results_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            f.write(r.model_dump_json() + "\n")
    with open(OUT / f"review_queue_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            for a in r.actions:
                if a["type"] in ("quote_card", "email_card", "flag"):
                    f.write(json.dumps(a) + "\n")
    with open(OUT / f"pipeline_{mode}{suffix}.jsonl", "w") as f:
        for r in results:
            for a in r.actions:
                if a["type"] == "pipeline":
                    f.write(json.dumps(a) + "\n")

    print(f"\nSaved {len(results)} results to outputs/results_{mode}{suffix}.jsonl")
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["rules", "single", "agent"], default="rules")
    parser.add_argument("--only", help="Run a single email id, e.g. E20")
    args = parser.parse_args()

    emails = load_inbox()
    if args.only:
        emails = [e for e in emails if e.id == args.only]
    process(emails, args.mode, suffix=f"_{args.only}" if args.only else "",
            show_steps=bool(args.only))
    if not args.only:
        print("Next: python evaluate.py")


if __name__ == "__main__":
    main()
