import os
import shutil

BASE_DIR = "Projects"

def move_receipt(project_name, file_path):

    target_folder = os.path.join(
        BASE_DIR,
        project_name,
        "Receipts"
    )

    os.makedirs(target_folder, exist_ok=True)

    file_name = os.path.basename(file_path)

    destination = os.path.join(
        target_folder,
        file_name
    )

    shutil.move(file_path, destination)

    return destination