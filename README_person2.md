# PaperTrail — Person 2: Document Pipeline

The pipeline reads receipt and invoice attachments routed by Person 1. It extracts
document details, checks the amounts, and suggests a project. It saves the results
for human review. It does not file documents or update the ledger.

## Run it

Use the `berin/document-pipeline` branch. From the project folder, with the
virtual environment active and the team API settings configured, run these commands
in order:

```powershell
python run_inbox.py --mode agent
python pdf_to_images.py
python run_pipeline.py
```

If you already have `outputs/page_images/manifest.jsonl` and the images it
references, start with `python run_pipeline.py`. To process just one example,
use `python run_pipeline.py --only E03`.

## For Person 4 (Manisha): review screen

Load `outputs/receipt_reviews_all.jsonl`. It contains one JSON record per line.
Use `receipt` for the extracted fields, `project_match` for the suggested project,
and `warnings` for anything the reviewer should check. A record with
`review_status: pending` is awaiting approval.

Start with **E03**. It should show `overhead`, a blank currency, and a
missing-currency warning. Check that the reviewer can enter a verified currency
and approve the corrected record. The generated output is not committed to
GitHub, so run the pipeline or ask me for the fictional E03 record.

## For Person 3: ledger

Use the corrected record after human approval. In the handoff test, E03 should
create no ledger entry before approval and exactly one afterward.

## What has been tested

The pipeline processed all 8 attachments routed from the 20 sample emails.
E02 and E06 left the project choice to a human. E03 flagged missing currency.
A separate test confirmed that the safeguard removes a duplicate HST line item
while preserving the tax amount. The review-to-ledger handoff still needs a
joint test.

## Multi-page PDFs

The pipeline reads all pages of one PDF together and returns one document record.

A fictional two-page invoice passed the test:
- Item details were read from page 1.
- Totals and payment status were read from page 2.

Run the test in the terminal:

    python test_multipage.py

The original multi-page example still needs testing through the app.