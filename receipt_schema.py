from typing import Literal
from datetime import date
from decimal import Decimal
from pydantic import BaseModel, Field


class ReceiptItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class Receipt(BaseModel):
    supplier: str | None = None
    receipt_date: date | None = None
    invoice_number: str | None = None
    items: list[ReceiptItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    tax_rate: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    payment_method: str | None = None
    payment_status: Literal["paid", "unpaid", "partially_paid"] | None = None
    is_refund: bool | None = None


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