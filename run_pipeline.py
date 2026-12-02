import argparse
import json
from pathlib import Path

from extract_receipt import extract_receipt
from project_matching import match_project
from receipt_validation import validate_amounts

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="Email ID, e.g. E02")
    args = parser.parse_args()

    manifest_path = ROOT / "outputs" / "page_images" / "manifest.jsonl"
    entries = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    emails = json.loads(
        (ROOT / "sample_inbox" / "emails.json").read_text(encoding="utf-8")
    )
    emails_by_id = {email["id"]: email for email in emails}

    selected = [
        entry
        for entry in entries
        if args.only is None or entry["email_id"] == args.only
    ]

    if not selected:
        raise SystemExit(f"No manifest entries for {args.only}.")

    records = []

    for entry in selected:
        record = {
            "email_id": entry["email_id"],
            "source_file": entry["filename"],
            "extraction_method": "vision_model",
            "review_status": "pending",
        }

        try:
            if entry["status"] != "ok":
                raise ValueError(f"Conversion status: {entry['status']}")

            if not entry["images"]:
                raise ValueError("No page images found for this document.")

            image_paths = []

            for image_name in entry["images"]:
                relative_path = Path(image_name.replace("\\", "/"))
                image_path = (ROOT / relative_path).resolve()

                if not image_path.is_relative_to(ROOT):
                    raise ValueError(
                        "Image path is outside the project folder."
                    )

                if not image_path.is_file():
                    raise FileNotFoundError(
                        f"Missing page image: {image_name}"
                    )

                image_paths.append(image_path)

            receipt = extract_receipt(image_paths)
            record["page_count"] = len(image_paths)

            notes = []
            kept_items = []

            for item in receipt.items:
                label = item.description.strip().upper()

                if (
                    label in {"HST", "HST 13%", "GST", "VAT"}
                    and receipt.tax is not None
                    and item.amount == receipt.tax
                ):
                    notes.append(
                        f"Excluded duplicate tax row: {item.description}"
                    )
                else:
                    kept_items.append(item)

            receipt = receipt.model_copy(
                update={"items": kept_items}
            )
            warnings = notes + validate_amounts(receipt)

            email = emails_by_id[entry["email_id"]]
            context = f"{email['subject']}\n{email['body']}"

            record.update({
                "receipt": receipt.model_dump(mode="json"),
                "warnings": warnings,
                "project_match": match_project(context),
                "processing_status": "ok",
            })

            print(
                f"{entry['email_id']}: "
                f"{receipt.supplier} | {receipt.total} {receipt.currency}"
            )
            print(f"Pages: {record['page_count']}")
            print(f"Project: {record['project_match']['project_id']}")
            print(f"Warnings: {warnings}")

        except Exception as error:
            record.update({
                "processing_status": "error",
                "error": str(error),
            })
            print(f"{entry['email_id']}: needs review - {error}")

        records.append(record)

    if args.only:
        output_name = f"receipt_reviews_{args.only}.jsonl"
    else:
        output_name = "receipt_reviews_all.jsonl"

    output_path = ROOT / "outputs" / output_name
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()