def calculate_project_summary(
        contract_amount,
        received_amount,
        spent_amount):

    pending = contract_amount - received_amount

    profit = received_amount - spent_amount

    return {
        "pending": pending,
        "profit": profit
    }