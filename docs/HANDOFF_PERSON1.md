# Handoff from Person 1 (Intake and Email Agent) - what my code produces and where you pick it up

Written 26 Oct 2026 by MJ. All data is fictional (example.com). Questions: ask MJ.

## 1. How to run my part (in this order)

```bash
source .venv/bin/activate
python run_inbox.py --mode agent              # sample inbox (20 emails) - or: python gmail_intake.py --mode agent
python evaluate.py                            # check: agent 100% category, 16/16 projects
python review_projects.py                     # HUMAN chooses the project for E02 and E06
python pdf_to_images.py                       # PDF pages -> PNG images for Person 2
python reply_drafts.py                        # reply drafts for client messages (human sends)
python file_documents.py                      # STARTER filing (Person 3 continues)
```

Gmail versions: add `--source gmail` (or use `gmail_intake.py`). Unseen test set: `--inbox unseen` / `--source unseen`.
File names get a suffix: nothing = sample inbox, `_unseen` = U01-U10, `_gmail` = from Gmail.

## 2. For Person 2 (Document pipeline)

| What | Where | Fields |
|---|---|---|
| Attachments the agent handed to you | `outputs/pipeline_agent<suffix>.jsonl` | `email_id`, `filename` |
| The original files | `sample_inbox/attachments/` (sample, unseen) or `inbox_attachments/<email id>/` (Gmail) | - |
| **Page images (ready for vision)** | `outputs/page_images/<email id>/<file>_page1.png` | - |
| List of images per email | `outputs/page_images/manifest<suffix>.jsonl` | `email_id`, `filename`, `images` (list of paths), `status` |
| Project hint from the email agent | `outputs/results_agent<suffix>.jsonl` | `project_id`, `project_status` (linked / needs_human / not_applicable) |

- Suspicious emails are never in these files: their attachments are never handed over or converted.
- To convert a file yourself: `from pdf_to_images import pdf_to_images` then `pdf_to_images(Path("x.pdf"), Path("out_dir"))`.
- The email agent already suggests a project (e.g. E01 -> tania-basement). Your Project Matching Agent can use it as a clue
  and confirm it from the document.

## 3. For Person 3 (Data, filing, ledger)

| What | Where |
|---|---|
| Project master list (contract, received, aliases) - humans maintain it, the AI only reads it | `project_registry.json` |
| Project chosen by a human | `outputs/human_decisions<suffix>.jsonl`: `email_id`, `project_id`, `decided_by`, `decided_at` |
| Filing STARTER (copies documents into `Projects/<Project>/<Receipts, Invoices, Quotes, Emails>/`) | `file_documents.py` - **TODO for you: add the ledger row** |
| Activity log (draft columns, waiting for your OK) | `activity_log.py` -> `outputs/activity_log.csv`. Call `log_activity(actor, component, action, item_id, project_id, details, status)` |

Overhead: company costs (fuel, gas, truck, office supplies, phone bill, software subscription) always go to the
`overhead` project - a code rule using the overhead aliases in `project_registry.json`.

## 4. For Person 4 – Manisha (app, orchestration, guardrails)

**Review queue (the cards):** `outputs/review_queue_agent<suffix>.jsonl` - one card per line, `type` says which card:

| type | Fields | Card in the app |
|---|---|---|
| `email_card` | `email_id`, `summary`, `project_id` | Inbox tab: client message |
| `quote_card` | `email_id`, `project_id`, `supplier`, `description`, `amount_as_written`, `amount`, `tax_rule`, `tax_name`, `tax`, `total`, `valid_until`, `status` (valid / expired / no expiry date), `days_left`, `checked_on`, `flags`, `summary` | Quotes tab. Show `flags` as warnings |
| `flag` | `email_id`, `reason`, `summary` | Red "suspicious - do not act" card. No action buttons |
| `ask_project` | `email_id`, `reason`, `candidates`, `summary` | Project dropdown (replaces `review_projects.py`) |

**Reply drafts:** `outputs/reply_drafts_agent<suffix>.jsonl`: `email_id`, `project`, `to`, `subject`, `body`,
`filled_by_code`, `flags`, `status` ("ready for human review" / "check before sending").
Show on the email card with **Edit** and **Copy** buttons. **No send button** - a human sends.

**All decisions + summaries:** `outputs/results_agent<suffix>.jsonl` (one line per email: `category`, `confidence`, `reason`,
`summary`, `route`, `project_id`, `project_status`, `actions`, `steps` = the agent's tool calls for a "show reasoning" view,
`notes` = safety messages). A readable overview: `outputs/summaries_agent<suffix>.md`.

**Guardrails already in my part:** untrusted email text in `<email>` tags; tool allowlist with no send/forward/delete/pay;
Azure content filter (layer 1); agent instructions (layer 2); code guardrail removes actions on suspicious emails (layer 3);
lookalike supplier check in code (layer 4); overhead rule in code; amounts calculated by code (Decimal); reply drafts
checked for typed amounts, risky promises and unverified senders.

**Demo date:** `.env` has `PAPERTRAIL_TODAY=2026-12-02` so quote expiry looks the same on presentation day.

## 5. Results to quote in the presentation

| | Rules | Single prompt | Agent |
|---|---|---|---|
| Category (20 emails) | 70% | 95% | **100%** |
| Projects (16) | 3/16 | 0/16 | **16/16** |
| Attacks caught (2) | 1/2 | 2/2 | **2/2** |
| Unseen test (10 emails) | 50%, missed fraud | 100%, 0/5 projects | **100%, 5/5 projects** |

Limitations: small, fictional test sets (the 10 unseen emails were AI-written, human-checked); AI answers can vary
slightly between runs; the AI's confidence score is not calibrated. See `docs/decision_log.md`.

## 6. Secrets - never share or upload

`.env`, `credentials.json`, `token.json`, `token_seed.json`, `token_drafts.json` (all in `.gitignore`).
