# PaperTrail – Decision and learning log

Fill in one row whenever the team decides something, tries something, or something fails.
Five minutes a week is enough. At the end, this log becomes the "Key decisions", "Known limitations"
and "Learnings" sections of the README and the presentation.

| Date | Who | Type | What happened / what we decided | Why | Result or next step |
|---|---|---|---|---|---|
| 2026-10-05 | Team | Decision | Always confirm: nothing is filed or sent without a human click | Bookkeeping errors are costly; human oversight | Applied to all cards |
| 2026-10-06 | Team | Decision | Use one LLM provider (OpenAI via ReDI's Azure/Foundry) | Fewer keys, less debugging, one data policy to explain | — |
| 2026-10-17 | MJ | Decision | Build the email agent on a fake sample inbox first, connect Gmail later | Start without Google setup; the demo still works if Gmail fails | 20 fake emails + answer key created |
| 2026-10-17 | MJ | Experiment | Ran the rules (keyword) baseline | Needed a "before AI" score | 70% category accuracy; missed 1 of 2 attack emails |
| 2026-10-20 | MJ | Experiment | Ran agent vs single prompt vs rules on 20 emails | Prove the agent adds value | Agent 100%, single prompt 95%, rules 70%. Agent's advantage: project linking (100% vs 0%) and actions |
| 2026-10-20 | MJ | Learning | Azure content filter blocked E19 (jailbreak) and the program crashed | Azure has its own safety layer | Added handling: blocked emails are flagged, not crashed. 3 safety layers |
| 2026-10-20 | MJ | Limitation | Test emails were written by the same person as the agent's instructions | Risk of "teaching to the test" | Ask a teammate for 10 unseen test emails |

**Type** = Decision · Experiment · Failure · Learning