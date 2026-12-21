"""The event gate's skip rule (no DB, no model)."""

from cipher.orchestration.extract_events import EVENT_GATE_LABELS, TRAVEL_GATE_LABELS, gate_scorer, gate_skip_reason
from cipher.schemas.content.email import EmailCategory, EmailClient

GMAIL = {"email_client": "gmail", "state": None, "labels": ["Inbox", "Category Updates"]}


def test_gmail_labels_map_to_common_categories():
    """Gmail `Category *` labels map to the common vocabulary; other clients have none."""
    labels = ["Inbox", "Category Purchases", "Category Updates"]
    assert EmailCategory.for_email(EmailClient.GMAIL, labels) == [EmailCategory.UPDATES, EmailCategory.PURCHASES]
    assert EmailCategory.for_email(EmailClient.OUTLOOK, labels) == []


def test_score_threshold():
    """Below the threshold the gate skips."""
    assert gate_skip_reason(0.5, GMAIL, threshold=0.4) is None
    assert gate_skip_reason(0.3, GMAIL, threshold=0.4) == "gate score below 0.40"


def test_client_category_and_state_skip_regardless_of_score():
    """The mail client's verdict skips even a high score."""
    promo = GMAIL | {"labels": ["Category Promotions"]}
    assert gate_skip_reason(0.99, promo, threshold=0.4) == "mail category: promotions"
    assert gate_skip_reason(0.99, promo, threshold=0.4, skip_categories=frozenset()) is None
    # the client's verdict is reported ahead of a low score
    assert gate_skip_reason(0.1, GMAIL | {"state": "spam"}, threshold=0.4) == "mail state: spam"
    # every state counts, not only the most definitive one (Trash outranks Spam)
    trashed_spam = GMAIL | {"labels": ["Trash", "Spam"], "state": "deleted"}
    assert gate_skip_reason(0.99, trashed_spam, threshold=0.4) == "mail state: spam"
    # stored categories win over labels (parsed after categories were added)
    assert gate_skip_reason(0.99, GMAIL | {"categories": ["promotions"]}, threshold=0.4) == "mail category: promotions"


def test_non_email_text_only_uses_the_score():
    """Non-email text is decided by the score alone."""
    assert gate_skip_reason(0.9, {"title": "report.pdf"}, threshold=0.4) is None
    assert gate_skip_reason(0.9, None, threshold=0.4) is None


def test_travel_gate_scores_travel_alone():
    """`--travel-only` asks GLiNER for the travel label only and scores by it; the default keeps the event labels."""
    asked: list[dict[str, str]] = []

    def classify(texts: list[str], labels: dict[str, str]) -> list[dict[str, float]]:
        asked.append(labels)
        return [{"travel": 0.7, "personal_event": 0.9, "membership": 0.2} for _ in texts]

    assert gate_scorer(classify, travel_only=True)(["a", "b"]) == [0.7, 0.7]
    assert gate_scorer(classify, travel_only=False)(["a"]) == [0.9]
    assert asked == [TRAVEL_GATE_LABELS, EVENT_GATE_LABELS]
