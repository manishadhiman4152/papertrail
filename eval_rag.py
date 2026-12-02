"""
eval_rag.py - how well does "Ask the documents" find the right passage? (Person 4, Manisha)

Compares three ways of searching the same documents, on the same questions:
  keyword     BM25 word matching (works offline, no API key)
  embeddings  OpenAI embeddings, similarity by meaning
  hybrid      both, merged by reciprocal rank fusion (what the app uses when the key allows)

Measures, per mode:
  Hit@1 / Hit@3   the expected passage is the first / in the first three results
  MRR             mean reciprocal rank of the expected passage (1.0 = always first)
  Answered right  the full Ask pipeline answers AND cites the expected passage
  Says not found  unanswerable questions correctly get "not found" (no guessing)
  Scope leaks     citations from another project (must always be 0)

Run:
  python eval_rag.py                 keyword only, offline (no key needed)
  python eval_rag.py --online        all three modes; AI answers and embeddings from the key in .env
  python eval_rag.py --online --save also writes the table to docs/rag_eval.md

The questions were written by us after the documents were written; the documents are fictional.
A small set (21 + 5 questions): results are indicative, not statistically strong.
"""

import argparse
import os
import tempfile
from datetime import date
from pathlib import Path

# (question, project scope or None, acceptable sources: (file or title part, section part))
ANSWERABLE = [
    ("Is the vanity included in the price?", "tania-basement", [("contract_tania", "Allowances")]),
    ("Who supplies the fridge and stove?", "tania-basement", [("contract_tania", "Not included")]),
    ("What are the working hours on site?", "tania-basement", [("contract_tania", "Site rules")]),
    ("What if the contractor finds damage behind the old walls?", "tania-basement",
     [("contract_tania", "Not included")]),
    ("Who books the inspections?", "tania-basement", [("contract_tania", "Scope of work")]),
    ("What is paid after the rough-in inspection?", "tania-basement", [("contract_tania", "Payment schedule")]),
    ("What happens if it rains and the stain can't be applied?", "harper-deck",
     [("contract_harper", "Schedule and weather")]),
    ("When is the deck supposed to be finished?", "harper-deck", [("contract_harper", "Schedule and weather")]),
    ("Is composite decking an option?", "harper-deck", [("contract_harper", "Change orders")]),
    ("How long is the warranty on the deck?", "harper-deck", [("contract_harper", "Warranty")]),
    ("Why does the deck need a permit?", "harper-deck", [("contract_harper", "Scope of work")]),
    ("What colour stain did the client choose?", "harper-deck", [("Email E14", "")]),
    ("Who pays for heating and hoarding in winter?", "osei-two-unit", [("contract_osei", "Winter conditions")]),
    ("What fire separation is required between the units?", "osei-two-unit", [("contract_osei", "Scope of work")]),
    ("Who does the electrical work?", "osei-two-unit",
     [("contract_osei", "Scope of work"), ("BrightWire", "")]),
    ("How long is the building envelope covered?", "osei-two-unit", [("contract_osei", "Warranty")]),
    ("What is the restocking fee for returns at Kitchener Lumber?", None, [("supplier-terms", "Kitchener Lumber")]),
    ("How do we confirm new bank details before paying a supplier?", None,
     [("change-order-and-warranty", "Paying suppliers")]),
    ("How fast do we respond to an urgent leak?", None, [("change-order-and-warranty", "Warranty claims")]),
    ("How much notice does Northline Concrete need for a pour?", None, [("supplier-terms", "Northline")]),
    ("What is the total of the Northline quote Q-774?", None, [("Q-774", "")]),
]

UNANSWERABLE = [
    ("Does the contract include a swimming pool?", "harper-deck"),
    ("Is the vanity included in the price?", "harper-deck"),        # it is - but only in Tania's contract
    ("What is the name of the Osei family's dog?", "osei-two-unit"),
    ("Do we offer financing plans to clients?", None),
    ("Is there a penalty if the job finishes late?", "tania-basement"),
]


def matches(chunk: dict, expected) -> bool:
    where = f"{chunk['source']} {chunk['title']}".lower()
    return any(f.lower() in where and s.lower() in chunk["section"].lower() for f, s in expected)


def run(modes, online: bool):
    from app import rag
    from app.config import settings
    from app.demo_data import build_demo

    base = Path(tempfile.mkdtemp(prefix="rag_eval_"))
    settings.configure(base, demo=True, suffix="", mode="agent")
    build_demo(settings.outputs)
    if not online:
        os.environ["PAPERTRAIL_RAG_OFFLINE"] = "1"
    rag.reset()
    index = rag.get_index()

    rows, details = [], []
    for mode in modes:
        if mode != "keyword" and not index.ensure_vectors():
            rows.append((mode, None, f"skipped: {index.embed_status}"))
            continue
        h1 = h3 = rr = answered = 0
        leaks = 0
        for q, pid, expected in ANSWERABLE:
            hits, used, _ = index.search(q, pid, mode)
            ranked = [h["chunk"].view() for h in hits]
            rank = next((i + 1 for i, c in enumerate(ranked) if matches(c, expected)), None)
            h1 += rank == 1
            h3 += bool(rank and rank <= 3)
            rr += 1 / rank if rank else 0
            r = rag.ask(q, pid, mode)
            ok = r["found"] and any(c["cited"] and matches(c, expected) for c in r["citations"])
            answered += ok
            leaks += sum(1 for c in r["citations"] if pid and c["project_id"] not in (pid, None))
            details.append((mode, q, pid, rank, ok, r["answered_by"]))
        notfound = 0
        for q, pid in UNANSWERABLE:
            r = rag.ask(q, pid, mode)
            notfound += not r["found"]
            leaks += sum(1 for c in r["citations"] if pid and c["project_id"] not in (pid, None))
            details.append((mode, q, pid, None, not r["found"], "should say not found"))
        n = len(ANSWERABLE)
        rows.append((mode, {"hit1": h1 / n, "hit3": h3 / n, "mrr": rr / n, "answered": answered / n,
                            "notfound": f"{notfound}/{len(UNANSWERABLE)}", "leaks": leaks}, ""))
    return rows, details, index


def table(rows) -> str:
    lines = ["| Search | Hit@1 | Hit@3 | MRR | Answered with the right source | Says \"not found\" when it should | Scope leaks |",
             "|---|---|---|---|---|---|---|"]
    for mode, m, note in rows:
        if m is None:
            lines.append(f"| {mode} | {note} | | | | | |")
        else:
            lines.append(f"| {mode} | {m['hit1']:.0%} | {m['hit3']:.0%} | {m['mrr']:.2f} | {m['answered']:.0%} "
                         f"| {m['notfound']} | {m['leaks']} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true", help="use the key in .env for embeddings and AI answers")
    ap.add_argument("--save", action="store_true", help="write docs/rag_eval.md")
    ap.add_argument("--details", action="store_true", help="print every question")
    args = ap.parse_args()
    modes = ["keyword", "embeddings", "hybrid"] if args.online else ["keyword"]
    rows, details, index = run(modes, args.online)
    out = table(rows)
    print(f"\n{len(ANSWERABLE)} answerable + {len(UNANSWERABLE)} unanswerable questions, "
          f"{len(index.chunks)} passages. Answers: {'AI from .env' if args.online else 'quotes (no AI)'}\n")
    print(out)
    if args.details:
        for d in details:
            print(" | ".join(str(x) for x in d))
    if args.save:
        doc = Path(__file__).parent / "docs" / "rag_eval.md"
        missed = [f"- `{m}` - {q} ({p or 'all projects'})" for m, q, p, rank, ok, by in details
                  if not ok]
        doc.write_text(
            f"# Ask the documents - retrieval evaluation\n\nRun on {date.today()} with "
            f"`python eval_rag.py{' --online' if args.online else ''} --save`. "
            f"{len(ANSWERABLE)} answerable + {len(UNANSWERABLE)} unanswerable questions over "
            f"{len(index.chunks)} passages (fictional contracts, emails, attachments). "
            f"Answers: {'AI from .env' if args.online else 'quotes, no AI'}.\n\n{out}\n\n"
            "## Missed or wrong\n\n" + ("\n".join(missed) or "- none") + "\n", encoding="utf-8")
        print(f"\nSaved {doc}")


if __name__ == "__main__":
    main()
