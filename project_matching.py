import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def contains_phrase(text: str, phrase: str) -> bool:
    """Match whole words, so 'gas' does not match 'Vegas'."""
    pattern = r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)"
    return bool(re.search(pattern, text, flags=re.IGNORECASE))


def match_project(context: str) -> dict:
    projects = json.loads(
        (ROOT / "project_registry.json").read_text(encoding="utf-8")
    )

    matches = []

    for project in projects:
        phrases = [project["name"], *project["aliases"]]
        matched_phrases = [
            phrase
            for phrase in phrases
            if phrase.strip() and contains_phrase(context, phrase)
        ]

        if matched_phrases:
            matches.append({
                "project_id": project["id"],
                "project_name": project["name"],
                "matched_phrases": matched_phrases,
            })

    # Follow the team's rule: general company costs go to Overhead.
    overhead = next(
        (match for match in matches if match["project_id"] == "overhead"),
        None,
    )

    candidates = [overhead] if overhead else matches

    if len(candidates) == 1:
        selected = candidates[0]
        return {
            "project_id": selected["project_id"],
            "project_status": "linked",
            "reason": "Matched: " + ", ".join(selected["matched_phrases"]),
            "candidates": candidates,
        }

    return {
        "project_id": None,
        "project_status": "needs_human",
        "reason": (
            "Several projects matched."
            if candidates
            else "No project clue found."
        ),
        "candidates": candidates,
    }


if __name__ == "__main__":
    examples = [
        "Materials for Tania basement job",
        "Receipt from RONA",
        "Fuel for the truck at the Harper job",
        "Materials for Tania and Osei",
    ]

    for text in examples:
        print(f"\nInput: {text}")
        print(json.dumps(match_project(text), indent=2))