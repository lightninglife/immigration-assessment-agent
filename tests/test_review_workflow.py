"""Sprint 17C: professional review transition tests."""

import pytest

from app.review_workflow import can_transition


STATUSES = (
    "draft",
    "in_review",
    "approved",
    "rejected",
)

ALLOWED = {
    ("draft", "in_review"),
    ("in_review", "approved"),
    ("in_review", "rejected"),
}


@pytest.mark.parametrize(
    "current_status,requested_status",
    [
        (current, requested)
        for current in STATUSES
        for requested in STATUSES
    ],
)
def test_review_transition_matrix(
    current_status,
    requested_status,
):
    expected = (
        current_status,
        requested_status,
    ) in ALLOWED

    assert can_transition(
        current_status,
        requested_status,
    ) is expected


def test_unknown_review_status_rejected():
    assert not can_transition("unknown", "approved")
    assert not can_transition("draft", "unknown")
