from openpyxl import load_workbook

FILE = "ERP_Data.xlsx"

def append_expense(data):

    wb = load_workbook(FILE)
    ws = wb["Expenses"]

    ws.append([
        data["project"],
        data["vendor"],
        data["date"],
        data["total"]
    ])

    wb.save(FILE)


def append_payment(data):

    wb = load_workbook(FILE)
    ws = wb["Payments"]

    ws.append([
        data["project"],
        data["amount"],
        data["date"]
    ])

    wb.save(FILE)


def append_quote(data):

    wb = load_workbook(FILE)
    ws = wb["Quotes"]

    ws.append([
        data["supplier"],
        data["amount"],
        data["valid_until"]
    ])

    wb.save(FILE)