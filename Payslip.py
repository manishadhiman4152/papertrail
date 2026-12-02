from sheets import append_expense

def add_payslip_expense(
        project,
        employee,
        amount,
        date):

    append_expense({
        "project": project,
        "vendor": employee,
        "date": date,
        "total": amount
    })