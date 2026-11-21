# PaperTrail - Person 4: ERP web app, orchestration and guardrails

The web app is where a human reviews everything the agents prepared. It reads Person 1's and
Person 2's output files, turns each item into a card, and **pauses each card in LangGraph until
someone clicks**. Only then does it call Person 3's ledger code or send a reply. Nothing is filed
or sent by the AI.

Branch: `person4/app` (built on `main` + `berin/document-pipeline` + `mandana`).

---

## Run it on Windows (PowerShell)

```powershell
cd "D:\Agentic AI\PaperTrail\papertrail-email"      # your project folder
.venv\Scripts\Activate.ps1                          # or create it: python -m venv .venv
pip install -r requirements.txt
```

**Demo (no API key, no Gmail, fictional data):**
```powershell
python -m app.run --demo
```
Open http://127.0.0.1:8000. To start the demo again from scratch: `python -m app.run --demo --reset`.

**Real mode (after Person 1 and Person 2 have run):**
```powershell
python run_inbox.py --mode agent        # Person 1: email agent
python reply_drafts.py                  # Person 1: reply drafts
python pdf_to_images.py                 # Person 1: PDF pages -> images
python run_pipeline.py                  # Person 2: extract, validate, match
python -m app.run                       # Person 4: the web app
```
Gmail inbox instead of the sample inbox: `python -m app.run --suffix _gmail`.
Click **Load new items** in the app whenever the agents have produced new output.

**Tests:**
```powershell
python -m pytest
```
80 tests, about 35 seconds, no API key needed.

If PowerShell refuses to activate the venv: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

---

## What is in the app

The look follows the team's "Paper Trail ERP" mock-up: a left rail (Work / Sheets / Tools), **teal for
automated steps, amber where a human decides**, red for guards, a light and a dark theme (button top right).

| Tab | What you do there |
|---|---|
| **Receipts** | One card per receipt/invoice: page image, extracted fields, warnings, suggested project, and **"This invoice is for"** an accepted quote (pre-selected when the supplier matches; filing the invoice closes that quote so it is not counted twice). **Confirm and file**, **Edit**, **Discard**. |
| **Inbox** | Suspicious emails (red, only Dismiss), "which project?" questions, payments to confirm, quote cards (**Save as quote**, **Mark accepted**, **Discard**), client messages with an editable reply draft (**Send**, **Save as draft**, **Copy reply**, **Dismiss**). |
| **Upload** | Batch upload of receipt photos/PDFs (Person 1's PDF-to-image + Person 2's extraction run live). Form to record a payment received. From a client email (**Record a payment...**), the email is shown on the left with its amounts as click-to-fill buttons. |
| **Dashboard** | Per project: contract, received, pending, spent, profit, bills still to pay, accepted quotes and **timeline status** (on track / at risk / behind). Click a project name for its own page: collected %, costs vs contract and vs money in, the **project timeline** (milestones, today, promised date, forecast finish; edit it and tick milestones off), a **pie of the contract** (spent / accepted quotes / left), a **pie of spending by supplier**, bills to pay, receipts with their filed files, quotes, payments, cards still waiting, and its activity. |
| **Activity log** | Every decision, from Person 3's action log. |

### Sending replies from the app

Client-message cards have a **Send** button, so the owner does not have to open Gmail. It is the
only action in the app that leaves the company, so it has the strictest rules:

- **Two clicks**: Send, then "Yes, send it" (shows the address). Nothing goes out on one click.
- **Only to the person who wrote**: the recipient is the email's sender and cannot be typed or changed.
  A draft addressed to anyone else is refused.
- **No blanks**: refused while the draft still has `{placeholders}` that the code did not fill.
- **Unknown address** (e.g. E16, a client writing from a new address): the card shows a
  "Before sending" box. Step 1: tick "I checked: this is really <client>". Step 2: **Fill in the
  amounts from the project records** - Person 1 left `{contract_total}` etc. blank on purpose; code
  fills them from the same figures as the Dashboard (never the AI). Or delete those words.
- **Text aimed at an AI** in the email: Send is disabled; reply from Gmail yourself.
- **Never twice**, logged with who sent it, and the reply goes into the same Gmail conversation.
- Suspicious (red) cards, receipts, quotes and payments have no send of any kind.

Turn real sending on in `.env` (needs Person 1's Gmail setup, same sign-in as reply drafts):
```
PAPERTRAIL_GMAIL_SEND=1
PAPERTRAIL_GMAIL_DRAFTS=1      # optional: "Save as draft" also puts it in Gmail > Drafts
```
In demo mode the button says **Send (demo)** and nothing really leaves. With sending off in real
mode, the button is disabled and **Save as draft** / **Copy reply** still work.

---

## How it works

```
Person 1 outputs/*.jsonl ─┐
Person 2 receipt_reviews ─┼─> app/adapters.py ──> ReviewItem cards
Upload page ──────────────┘                         │
                                                    v
                         app/graph.py (LangGraph, one thread per card)
                         prepare ──> human_review [interrupt: PAUSE] ──> commit ──> END
                                          ^  rule broken / duplicate   │
                                          └────────────────────────────┘
                                                    │ only after a click
                                                    v
                         app/actions.py (allowlist) ──> app/ledger.py ──> ERP_Data.xlsx,
                                                                         Projects/<Project>/...,
                                                                         database.db (action log)
```

| File | What it does |
|---|---|
| `schemas.py` (shared) | All team models in one file; `app/models.py` just imports them |
| `app/agent_graph.py` | The whole flow for one email as ONE LangGraph graph: agent <-> tools loop, Person 1's code rules, reply drafts, receipt reading, cards, parallel human review |
| `app/memory.py` | Long-term memory: what humans decided before for a supplier, read before keyword matching |
| `app/adapters.py` | Person 1/2 output files -> cards. All email/document text cleaned as untrusted |
| `app/graph.py` | The review subgraph with `interrupt()` (used by the email graph and by the card graph); SQLite checkpoints, so waiting cards survive a restart |
| `app/guardrails.py` | Pydantic checks on AI output, action allowlist, untrusted-text scanner, decision checks |
| `app/actions.py` | The complete list of things a click can do. One outbound action (reply to sender); no forward/delete/pay |
| `app/gmail_client.py` | Gmail draft + send (off by default), threads replies under the original email |
| `app/ledger.py` | Commit step + dashboard figures (Option A: fills Person 3's gaps, see below) |
| `app/schedule.py` | Project timelines (`project_schedules.json`, entered by the owner) and the on track / at risk / behind maths |
| `app/service.py` | Review queue, upload channel, payments |
| `app/main.py`, `app/static/` | FastAPI backend and the HTML/JS pages |
| `app/demo_data.py` | Fictional demo data built with the team's real code (only the AI reading is typed in) |
| `tests/` | Guardrails, prompt injection, adapters vs answer key, pause/resume, ledger, end-to-end API |

## Guardrails (for the presentation)

1. **Pydantic on every model output**: extraction results that don't fit the form become a warning
   on the card ("enter the fields by hand"), never a ledger row.
2. **Allowlist, one outbound action**: each card type has a fixed set of buttons. The only thing
   that leaves the company is a reply to the person who wrote (see "Sending replies"). The app refuses
   to start if anyone adds another send/forward/delete/pay action.
3. **Untrusted data**: email and receipt text is cleaned, scanned for instructions aimed at an AI
   (flagged on the card), shown with `textContent` only, and the page blocks inline scripts (CSP).
4. **Human decisions are checked too**: no project = no filing ("never guess"), unknown projects,
   negative amounts, bad dates and non-editable fields are refused; the card stays pending.
5. **Append-only ledger**: rows are only added; the same card or the same invoice is never filed
   twice; documents are **copied**, never moved or overwritten.
6. **Human in the loop by design**: the commit code can only run after LangGraph is resumed by a click.

---

## Option A: what the app adds on top of Person 3's code (Mandana's files are unchanged)

| Gap in `mandana` branch | What `app/ledger.py` does |
|---|---|
| `ERP_Data.xlsx` did not exist (every write crashed) | Creates it with Expenses, Quotes, Payments and headers |
| Expense row had 4 columns | Adds invoice no., subtotal, HST, currency, paid/unpaid, refund, category, receipt link, review id, approved by, time. **First 4 columns keep Mandana's order**, so `Payslip.py` rows still line up |
| `chat_tools.py` used a hard-coded `P001` | Spent/received come from the sheet + `project_registry.json` |
| `move_receipt` moved files, Receipts only | Copies into `Projects/<Project>/Receipts` or `Quotes` (Overhead -> `Projects/Overhead`) |
| Money as float | `Decimal` for all maths |
| - | Mandana's `calculate_project_summary()` and `logger.py` are used as they are |

## The email agent inside the app (one LangGraph graph)

**Inbox -> Run email agent** runs `app/agent_graph.py` on every new email of the chosen inbox (needs the
key in `.env`). Each email is one saved graph run; its cards appear in the app and wait at the review
pause. `GET /api/agent/trace/<email id>` shows the agent's tool calls, the code notes and which cards
were decided. The tests run the same graph with a fake model (`tests/fake_llm.py`).

## Still open for the team

- **Send button**: MJ's handoff (`docs/HANDOFF_PERSON1.md`) asked for no Send button; we added one
  with the safeguards above. Please update the handoff so the docs match.
- **Person 2**: the rapidfuzz first pass and OpenAI for unclear matches are not built yet. (The memory
  of human decisions is now in `app/memory.py`.) `run_pipeline.py` reads only `sample_inbox/emails.json` (not Gmail)
  and only page 1 of a PDF.
- **Person 3**: payment extraction from an e-transfer screenshot (OpenAI) is not built; the app has a
  manual payment form for now. `chat_tools.py` could call `app.ledger.project_summaries()`.
- **Demo date**: quote expiry uses `PAPERTRAIL_TODAY` from `.env` (Person 1), so the demo looks the same on the day.

## How the timeline status is worked out (no AI)

The owner enters a start date, the finish date promised to the client, and milestones with planned
dates, and ticks them off as the work is done (**Mark done today** or **Edit timeline**).

- **Running late by** = the larger of: how late the last finished milestone was, and how many days
  the next open milestone is overdue.
- **Forecast finish** = promised date + running late by (the rest of the plan shifts by the delay).
- **Behind**: a milestone is overdue, or the promised date has passed. **At risk**: nothing overdue,
  but the forecast is after the promised date. **On track**: otherwise. **Finished / finished late** when all are done.
