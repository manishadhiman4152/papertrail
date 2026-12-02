from summary_engine import calculate_project_summary

projects = {
    "P001": {
        "contract": 50000,
        "received": 35000,
        "spent": 20000
    }
}

def get_pending(project_id):

    project = projects[project_id]

    result = calculate_project_summary(
        project["contract"],
        project["received"],
        project["spent"]
    )

    return result["pending"]


def get_profit(project_id):

    project = projects[project_id]

    result = calculate_project_summary(
        project["contract"],
        project["received"],
        project["spent"]
    )

    return result["profit"]