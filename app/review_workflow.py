"""Sprint 17C: deterministic professional review transitions."""

from .review_models import ReviewStatus


ALLOWED_TRANSITIONS = {
    "draft": frozenset({"in_review"}),
    "in_review": frozenset({"approved", "rejected"}),
    "approved": frozenset(),
    "rejected": frozenset(),
}


def can_transition(
    current_status: ReviewStatus,
    requested_status: ReviewStatus,
) -> bool:
    """Return whether a review state change is permitted."""
    return requested_status in ALLOWED_TRANSITIONS.get(
        current_status, frozenset()
    )
