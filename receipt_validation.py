from decimal import Decimal
from receipt_schema import Receipt


def validate_amounts(receipt: Receipt) -> list[str]:
    """Return warnings without changing the receipt."""
    warnings = []

    if not receipt.currency or not receipt.currency.strip():
        warnings.append("Currency is missing; human review required.")

    tolerance = Decimal("0.01")

    # Check that item amounts add up to the subtotal.
    if receipt.items and receipt.subtotal is not None:
        if all(item.amount is not None for item in receipt.items):
            items_total = sum(
                (item.amount for item in receipt.items),
                Decimal("0"),
            )
            if abs(items_total - receipt.subtotal) > tolerance:
                warnings.append("Item amounts do not match the subtotal.")
        else:
            warnings.append("Some item amounts are missing.")

    # Check that subtotal plus tax equals total.
    amounts = (receipt.subtotal, receipt.tax, receipt.total)

    if all(value is not None for value in amounts):
        calculated_total = receipt.subtotal + receipt.tax

        if abs(calculated_total - receipt.total) > tolerance:
            warnings.append("Subtotal plus tax does not match the total.")
    else:
        warnings.append("Subtotal, tax, or total is missing.")

    return warnings


if __name__ == "__main__":
    # Correct example: should produce no warnings.
    correct = Receipt(
        subtotal="1019.08",
        tax="132.48",
        total="1151.56",
    )
    print("Correct example:", validate_amounts(correct))

    # Deliberate error: should produce a warning.
    incorrect = correct.model_copy(update={"total": Decimal("1200.00")})
    print("Incorrect example:", validate_amounts(incorrect))