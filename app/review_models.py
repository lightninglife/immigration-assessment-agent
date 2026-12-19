"""Sprint 17: Professional review workflow models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ReviewStatus = Literal[
    "draft",
    "in_review",
    "approved",
    "rejected",
]


class CreateReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_notes: str = Field(default="", max_length=2000)


class ReviewTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    status: Literal["in_review", "approved", "rejected"]
    reviewer_notes: str = Field(default="", max_length=2000)
