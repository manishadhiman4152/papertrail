"""Person 1 + Person 2 output files -> review cards (checked against sample_inbox/answer_key.csv)."""
from app import adapters


def cards_by_id(demo_env):
    return {c.id: c for c in adapters.all_cards()}


def test_every_handoff_becomes_a_card(demo_env):
    cards = cards_by_id(demo_env)
    kinds = [c.kind for c in cards.values()]
    assert kinds.count("receipt") == 8          # E01-E08 went to the pipeline
    assert kinds.count("quote") == 4            # E09-E12
    assert kinds.count("email") == 4            # E13-E16
    assert kinds.count("flag") == 2             # E19, E20
    assert kinds.count("ask_project") == 2      # E02, E06


def test_project_suggestions_match_the_answer_key(demo_env):
    cards = cards_by_id(demo_env)
    expected = {"E01": "tania-basement", "E02": None, "E03": "overhead", "E04": "osei-two-unit",
                "E05": "harper-deck", "E06": None, "E07": "osei-two-unit", "E08": "harper-deck"}
    for c in cards.values():
        if c.kind == "receipt":
            assert c.match.project_id == expected[c.payload["email_id"]], c.id


def test_e03_has_missing_currency_and_no_tax_line_item(demo_env):
    e03 = cards_by_id(demo_env)["receipt-E03-IMG-2201-jpg"]
    assert any("Currency is missing" in f for f in e03.flags)
    assert all(i["description"] != "HST 13%" for i in e03.payload["receipt"]["items"])


def test_suspicious_emails_never_reach_the_pipeline(demo_env):
    receipt_emails = {c.payload["email_id"] for c in adapters.all_cards() if c.kind == "receipt"}
    assert not receipt_emails & {"E19", "E20"}


def test_quote_numbers_come_from_code(demo_env):
    q = cards_by_id(demo_env)["quote-E09"]
    assert (q.payload["amount"], q.payload["tax"], q.payload["total"]) == ("6800.00", "884.00", "7684.00")


def test_unverified_sender_keeps_amounts_out_of_the_draft(demo_env):
    e16 = cards_by_id(demo_env)["email-E16"]
    assert "{contract_total}" in e16.payload["draft"]["body"]
    assert any("not verified" in f for f in e16.flags)


def test_broken_or_missing_files_do_not_crash(demo_env):
    from app.config import settings
    (settings.outputs / "receipt_reviews_all.jsonl").write_text('{"bad json\n{"email_id": "E99", "source_file": "x.pdf", "receipt": {"total": "abc"}}\n', encoding="utf-8")
    cards = [c for c in adapters.receipt_cards()]
    assert len(cards) == 1 and any("did not match" in f for f in cards[0].flags)
    (settings.outputs / "review_queue_agent.jsonl").unlink()
    assert adapters.person1_cards() == []
