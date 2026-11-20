"""
receipt_schema.py - Person 2's receipt models. They now live in the shared schemas.py;
this file only imports them, so `from receipt_schema import Receipt` keeps working.
"""

from schemas import Receipt, ReceiptItem  # noqa: F401


if __name__ == "__main__":
    # Manually entered reference values, not AI extraction.
    example = Receipt(
        supplier="RONA WATERLOO",
        receipt_date="2026-10-14",
        invoice_number="R-56204",
        items=[
            ReceiptItem(
                description="Drywall 5/8 Type X 4x8",
                quantity="40",
                unit_price="22.98",
                amount="919.20",
            ),
            ReceiptItem(
                description="Joint compound 17 L",
                quantity="4",
                unit_price="24.97",
                amount="99.88",
            ),
        ],
        subtotal="1019.08",
        tax="132.48",
        tax_rate="0.13",
        total="1151.56",
        currency="CAD",
        payment_method="card",
        is_refund=False,
    )

    print(example.model_dump_json(indent=2))