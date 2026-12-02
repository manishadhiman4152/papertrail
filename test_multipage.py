from decimal import Decimal
from pathlib import Path
import pymupdf

from pdf_to_images import pdf_to_images
from extract_receipt import extract_receipt

ROOT = Path(__file__).resolve().parent
TEST_DIR = ROOT / "outputs" / "multipage_test"


def main():
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = TEST_DIR / "two_page_invoice.pdf"

    with pymupdf.open() as document:
        page1 = document.new_page()
        page1.insert_text(
            (60, 70),
            "FICTIONAL TEST - PAGE 1 OF 2\n\n"
            "Supplier: TEST MATERIALS LTD\n"
            "Invoice: MULTI-001\n"
            "Date: 2026-11-26\n\n"
            "Item: Timber boards\n"
            "Quantity: 10\n"
            "Unit price: 20.00\n"
            "Line amount: 200.00\n\n"
            "Totals appear on page 2.",
            fontsize=14,
        )

        page2 = document.new_page()
        page2.insert_text(
            (60, 70),
            "FICTIONAL TEST - PAGE 2 OF 2\n\n"
            "Invoice: MULTI-001\n\n"
            "Subtotal: 200.00\n"
            "HST 13%: 26.00\n"
            "Total CAD: 226.00\n"
            "Status: UNPAID\n"
            "Full amount due: CAD 226.00",
            fontsize=14,
        )
        document.save(pdf_path)

    images = pdf_to_images(pdf_path, TEST_DIR / "pages")
    print(f"Converted pages: {len(images)}")

    receipt = extract_receipt(images)
    print(receipt.model_dump_json(indent=2))

    assert len(images) == 2, "Expected two page images."
    assert len(receipt.items) == 1, "Expected one goods line item."

    item = receipt.items[0]
    assert "timber" in item.description.lower(), "Page 1 item missing."
    assert item.amount == Decimal("200.00"), "Incorrect item amount."
    assert receipt.invoice_number == "MULTI-001"
    assert receipt.subtotal == Decimal("200.00")
    assert receipt.tax == Decimal("26.00")
    assert receipt.total == Decimal("226.00"), "Page 2 total incorrect."
    assert receipt.currency == "CAD"
    assert receipt.payment_status == "unpaid"

    print("\nPASS: page 1 item and page 2 totals extracted correctly.")


if __name__ == "__main__":
    main()