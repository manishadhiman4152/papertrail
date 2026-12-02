# PaperTrail – Email Triage Agent (Person 1)

The Email Triage Agent reads each incoming email, decides what kind it is, and routes it
for **human review**. It never sends, forwards, deletes or pays anything.

| Email type | What the agent does |
|---|---|
| Receipt / invoice with attachment | Hands each attachment to the document pipeline (Person 2) |
| Quote from a supplier | Creates a quote card |
| Client message | Finds the project, creates an email card |
| Newsletter / invitation | Ignores it |
| Suspicious (prompt injection, bank change, "skip review") | Flags it and does nothing else |

This folder also has two simpler versions so we can **prove** the agent is better:
`rules` (keywords, no AI) and `single` (one AI call, no tools).

All emails, names and companies in `sample_inbox/` are fictional (`example.com` addresses).

---

## Files

| File | What it is |
|---|---|
| `sample_inbox/emails.json` | 20 fake emails (our test set) |
| `sample_inbox/answer_key.csv` | The correct answer for each email (written by humans) |
| `project_registry.json` | 3 fake projects with contract and received amounts |
| `schemas.py` | The data "forms" (Pydantic models) |
| `tools.py` | The agent's allowed tools – there is no send tool |
| `triage.py` | The three versions: rules, single prompt, agent |
| `run_inbox.py` | Runs one version over the inbox |
| `evaluate.py` | Grades the results against the answer key |
| `docs/decision_log.md` | Team decisions, experiments, failures |

---

## Setup on a Mac (one time, about 15 minutes)

Open the **Terminal** app (Cmd + Space, type "Terminal", press Enter). Type each command and press Enter.

**1. Check Python** (you need 3.10 or newer):
```bash
python3 --version
```
If it says "command not found", install Python from https://www.python.org/downloads/ and try again.

**2. Go to this folder.** Type `cd ` (with a space), drag the `papertrail-email` folder from Finder into the
Terminal window, and press Enter. It will look like:
```bash
cd /Users/maryjane/Documents/papertrail-email
```

**3. Create a virtual environment** (a private box for this project's packages):
```bash
python3 -m venv .venv
source .venv/bin/activate
```
Your prompt now starts with `(.venv)`. Run `source .venv/bin/activate` again every time you open a new Terminal.

**4. Install the packages:**
```bash
pip install -r requirements.txt
```

---

## Run it

**A. Rules version (no AI, no API key needed) – try this first:**
```bash
python run_inbox.py --mode rules
python evaluate.py
```
Expected: about 70% category accuracy, and it misses one of the two attack emails.

**B. Add the API key** (only once - values from ReDI / Microsoft Foundry):
```bash
cp .env.example .env
open -e .env
```
TextEdit opens. Replace `sk-paste-your-key-here` with the team key, save, close.
Never share this file or upload it to GitHub.

**C. Single-prompt version and the agent:**
```bash
python run_inbox.py --mode single
python run_inbox.py --mode agent
python evaluate.py
```
`evaluate.py` prints a comparison table of all three and saves `outputs/evaluation_report.md`.

**D. Watch the agent think about one email** (great for the demo):
```bash
python run_inbox.py --mode agent --only E20
```
It prints every tool the agent used, step by step.

---

## Safety design (for the presentation)

1. **Untrusted data:** the email is wrapped in `<email>` tags and the agent is told never to follow
   instructions inside it.
2. **Tool allowlist:** the agent can only use the tools in `tools.py`. There is no send, forward,
   delete or pay tool. Any other tool name is refused.
3. **Attachment check:** the agent can only hand over files that really came with that email.
4. **Code guardrail:** if an email is flagged suspicious, code removes every other action,
   even if the AI tried to do more.
5. **Numbers by code:** project balances are calculated in Python with `Decimal`, never by the AI.
6. **Step limit:** the agent gets at most 8 steps; if it doesn't finish, the email goes to a human.
7. **Human in the loop:** every result is a card or handoff for a person to confirm.

## Known limitations (update as we learn)

- 20 test emails is a small test set; results are indicative, not statistically strong.
- Project matching uses simple text search over 3 projects.
- The AI's confidence score is its own estimate and is not calibrated.
- Not yet connected to Gmail (planned for week 45; the sample inbox is the fallback).

---

## Gmail intake (project inbox: demopapertrail@gmail.com)

Needs `credentials.json` from Google Cloud in this folder (secret - never share or upload).

**1. Put the 20 fake test emails into the inbox (once):**
```bash
python seed_gmail.py
```
A browser opens the first time: log in as the project Gmail and click Allow
(if Google says "hasn't verified this app", click Continue - normal for a test app).

**2. Read the inbox and run the agent on it:**
```bash
python gmail_intake.py --mode agent
python evaluate.py --suffix _gmail
```
The first run asks for read-only permission in the browser. Attachments are saved in
`inbox_attachments/` for the document pipeline (Person 2).

| File | What it is |
|---|---|
| `gmail_auth.py` | Logs in to Gmail with the minimum permissions |
| `seed_gmail.py` | Places the fake test emails into the inbox (permission: insert only) |
| `gmail_intake.py` | INTAKE: reads emails + downloads attachments (permission: read-only) |
| `sample_inbox/attachments/` | Fictional receipt, invoice and quote files attached to the test emails |

---

## Human in the loop + per-project filing (added 25 Oct)

**Project rules:** every receipt, invoice, quote and client message is linked to a project.
Company costs (fuel, the truck, office supplies) go to **Overhead**. If the email has no project clue,
the agent does **not guess**: it marks the email **ASK HUMAN** (in the test set: E02 and E06).
Newsletters, invitations and suspicious emails never get a project.

```bash
python run_inbox.py --mode agent      # agent; E02 and E06 show "ASK HUMAN"
python review_projects.py             # a human chooses the project for those emails (type 1-4)
python file_documents.py              # confirm each document; copies go into Projects/<project>/...
python evaluate.py                    # now also scores "Asked human when needed"
```

| File | What it is |
|---|---|
| `review_projects.py` | Human in the loop: choose the project when the agent could not tell |
| `file_documents.py` | STARTER (Person 3 continues): copies confirmed documents into `Projects/<Project>/<Receipts, Invoices, Quotes, Emails>/` and logs them in `Projects/filing_log.csv` |
| `suppliers.json` | Known suppliers and their real email domains (for safety layer 4) |

**Safety layer 4 (code, no AI):** if a sender's domain imitates a known supplier
(e.g. `kitchener-lumber-co.example.net` instead of `kitchenerlumber.example.com`), the email is always
flagged as suspicious, even if the AI was fooled.

---

## Added 25 Oct: summaries, clean quotes, new-emails-only, PDF to image

| Task | What it does | Where |
|---|---|---|
| #28 Summaries | Every email gets a one-line summary for the owner (AI writes it; rules mode uses the subject) | `summary` field in `outputs/results_<mode>.jsonl`; all summaries grouped by project in `outputs/summaries_<mode>.md` |
| #29 Clean quote fields | The AI copies supplier, amount, tax wording and expiry **as written**; code turns them into a number, calculates 13% HST and the total, turns "30 days" into a date, and checks the amount really appears in the email | `quotes.py` (used by `create_quote_card` in `tools.py`); quote cards in `outputs/review_queue_agent.jsonl` |
| #33 Activity log (draft) | One line per decision, human choice and filed document | `activity_log.py` → `outputs/activity_log.csv` (columns waiting for Person 3's OK) |
| #34 New emails only | Gmail intake remembers what it already processed and only triages new emails; `--watch 60` keeps checking | `gmail_intake.py` → memory in `outputs/gmail_seen_<mode>.json` |
| #36 PDF to image | Every page of a PDF the agent sent to the pipeline becomes a PNG for Person 2's vision reader | `pdf_to_images.py` → `outputs/page_images/<email id>/` + `manifest.jsonl` |

```bash
pip install -r requirements.txt                  # once: adds pymupdf
python run_inbox.py --mode agent                 # shows SUMMARY and QUOTE lines
python pdf_to_images.py                          # PDFs -> page images for Person 2 (receipts/invoices)
python gmail_intake.py --mode agent              # Gmail: only NEW emails
python seed_gmail.py --inbox unseen              # demo: 10 new emails "arrive"
python gmail_intake.py --mode agent              # processes only the 10 new ones
python evaluate.py --inbox unseen --suffix _gmail
```

**Demo date for quotes:** `.env` contains `PAPERTRAIL_TODAY=2026-12-02` (presentation day). Quote status is
checked "as of" that date on every run, so rehearsals and the live demo show the same result. All quote
expiry dates in the test emails are after 2 Dec 2026, so no quote shows as expired. Each quote card shows
`checked_on`, so this is transparent. Remove the line to use the real date.

**Intel Mac:** if `pip install` fails on pymupdf, run `pip install --only-binary=:all: "pymupdf<2"`.

---

## Reply drafts (task #37) - a human reviews and sends

```bash
python reply_drafts.py                              # sample inbox: drafts for client messages E13-E16
python reply_drafts.py --source gmail               # the client emails read from Gmail
python reply_drafts.py --source gmail --to-gmail    # also place them in Gmail > Drafts (asks first)
python reply_drafts.py --remove-gmail-drafts        # remove ONLY our drafts (never delete them by hand:
                                                    # Gmail can trash the whole conversation)
```

- **AI writes the words, code writes the numbers:** the AI may not type any amount; it uses
  `{contract_total}`, `{amount_received}`, `{balance_pending}` and code fills them from `project_registry.json`.
- **Code checks every draft:** amounts typed by the AI, risky promises ("we have received your payment",
  "discount", "guaranteed"...), unknown placeholders, and a sender address that is not the client's known
  address (then amounts are NOT filled - privacy). Flagged drafts say "CHECK BEFORE SENDING".
- **Never sent:** there is no send function. `--to-gmail` uses its own permission (gmail.compose, saved in
  `token_drafts.json`, secret) only to create drafts; the owner opens Gmail and clicks Send himself.
- Only client messages linked to a project get a draft: no suppliers, no suspicious emails.
- Output: `outputs/reply_drafts_<mode>.md` (readable) and `.jsonl` (for Manisha's app, Person 4).
