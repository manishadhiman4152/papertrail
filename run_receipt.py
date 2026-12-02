import json
from pathlib import Path

from receipt_schema import Receipt
from receipt_validation import validate_amounts
from project_matching import match_project

ROOT = Path(__file__).resolve().parent


def main():
    # Read manually prepared data until AI extraction is connected.
    input_path = ROOT / "outputs" / "receipt_E01_extracted.json"
    receipt = Receipt.model_validate_json(
        input_path.read_text(encoding="utf-8")
    )

    warnings = validate_amounts(receipt)
        # Temporary test context; later we will read the actual source email.
    inbox_path = ROOT / "sample_inbox" / "emails.json"
    emails = json.loads(inbox_path.read_text(encoding="utf-8"))

    email = next(item for item in emails if item["id"] == "E01")
    email_context = f"{email['subject']}\n{email['body']}"
    project_match = match_project(email_context)

    # Prepare a record for human review.
    result = {
        "source_file": "receipt_R-56204.pdf",
        "extraction_method": "vision_model",
        "receipt": receipt.model_dump(mode="json"),
        "warnings": warnings,
        "project_match": project_match,
        "review_status": "pending",
    }

    output_path = ROOT / "outputs" / "receipt_review_test.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, indent=2),
        encoding="utf-8",
    )

    print(f"Supplier: {receipt.supplier}")
    print(f"Total: {receipt.total} {receipt.currency}")
    print(f"Warnings: {warnings}")
    print(f"Saved: {output_path}")
    print(f"Suggested project: {project_match['project_id']}")
    print(f"Project reason: {project_match['reason']}")
    print("Status: pending human review")


if __name__ == "__main__":
    main()
