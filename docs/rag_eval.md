# Ask the documents - retrieval evaluation

Run on 2026-11-28 with `python eval_rag.py --save`. 21 answerable + 5 unanswerable questions over 85 passages (fictional contracts, emails, attachments). Answers: quotes, no AI.

| Search | Hit@1 | Hit@3 | MRR | Answered with the right source | Says "not found" when it should | Scope leaks |
|---|---|---|---|---|---|---|
| keyword | 81% | 95% | 0.87 | 86% | 5/5 | 0 |

## Missed or wrong

- `keyword` - When is the deck supposed to be finished? (harper-deck)
- `keyword` - What colour stain did the client choose? (harper-deck)
- `keyword` - How much notice does Northline Concrete need for a pour? (all projects)
