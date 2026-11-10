from sheets import append_payment

def register_payment(project,
                     amount,
                     date):

    data = {
        "project": project,
        "amount": amount,
        "date": date
    }

    append_payment(data)

    return {
        "status": "saved"
    }