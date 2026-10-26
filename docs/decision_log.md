# PaperTrail – Decision and learning log

Fill in one row whenever the team decides something, tries something, or something fails.
Five minutes a week is enough. At the end, this log becomes the "Key decisions", "Known limitations"
and "Learnings" sections of the README and the presentation.

| Date | Who | Type | What happened / what we decided | Why | Result or next step |
|---|---|---|---|---|---|
| 2026-10-05 | Team | Decision | Always confirm: nothing is filed or sent without a human click | Bookkeeping errors are costly; human oversight | Applied to all cards |
| 2026-10-06 | Team | Decision | Use one LLM provider (OpenAI) | Fewer keys, less debugging, one data policy to explain | — |
| 2026-10-17 | MJ | Decision | Build the email agent on a fake sample inbox first, connect Gmail later | Start without Google setup; the demo still works if Gmail fails | 20 fake emails + answer key created |
| 2026-10-25 | MJ | Experiment | Unseen test: 10 new emails (ChatGPT-written, human-checked) | Fairer test: emails the agent was not tuned on | Agent 100% category, 5/5 projects; single 100%/0/5; rules 50%, missed the fraud. Limitation: AI-written test data |
| 2026-10-25 | MJ | Decision | Quotes: the AI copies amount, tax wording and expiry as written; code calculates the number, 13% HST, total and expiry date, and checks the amount is in the email | "AI reads, code calculates" - no invented or miscalculated numbers | `quotes.py`; an invented amount is flagged |
| 2026-10-25 | MJ | Decision | Gmail intake remembers processed emails in a local file instead of marking them read in Gmail | Keeps the Gmail permission read-only (safer) | `outputs/gmail_seen_<mode>.json`; `--all` to start over |
| 2026-10-25 | MJ | Decision | PDF to image stays with Person 1 (as in the team plan) and converts only files the agent sent to the pipeline | Attachments of suspicious emails are never opened or converted | `pdf_to_images.py` |
| | | Experiment | | | |
| | | Failure | | | |

**Type** = Decision · Experiment · Failure · Learning
| 2026-10-25 | MJ | Decision | Quote expiry dates in the test emails moved after 2 Dec; quotes checked "as of" PAPERTRAIL_TODAY=2026-12-02 | No quote shows as expired on presentation day; rehearsals and demo give the same result | E09, E10, E11 (60 days), E12, U03 + Q-774.pdf, BrightWire PDF |
| 2026-10-25 | MJ | Learning | One agent run put E02 (store receipt, no job clue) in Overhead instead of asking a human; other runs asked correctly | AI answers can vary between runs | Clarified the rule (materials are job costs, never overhead). Limitation: results can vary slightly per run |
| 2026-10-26 | MJ | Failure | After the E02 rule fix, E03 (fuel, "on the way to the Harper job") went to Harper instead of Overhead | The new "materials are job costs" line made the AI forget the fuel exception | Rewrote the rule: fuel/truck ALWAYS overhead, even if a job is mentioned (with this exact example). Lesson: fixing one prompt rule can break another, so rerun the full test after every change |
| 2026-10-26 | MJ | Decision | Overhead became a CODE rule: a receipt/invoice with an overhead word (fuel, gas, truck, office supplies...) always goes to Overhead | Two prompt rewrites did not stop the AI linking E03 ("on the way to the Harper job") to Harper. Business rules that must always hold belong in code, like the supplier check | E03 -> overhead with a note. Limitation: a word like "truck" in a delivery note could trigger it; a human can still change the project |
| 2026-10-26 | MJ | Decision | Reply drafts (#37): AI writes the wording with placeholders, code fills amounts and checks for typed amounts, risky promises and unverified senders; nothing is sent | Numbers and commitments are the owner's decision; GDPR: no balances to an unverified address | reply_drafts.py; Gmail Drafts optional with its own token (gmail.compose) |
| 2026-10-26 | MJ | Failure | Deleting drafts by hand in Gmail trashed 6 client conversations; after restoring them, intake read our own 6 drafts as new emails (36 instead of 30) | Gmail labels a whole conversation; drafts inside got the Inbox label | Restored from Trash. Fix: intake reads incoming mail only (no drafts/sent); new command reply_drafts.py --remove-gmail-drafts removes only our drafts |

