"""Sprint 24C assessment response parity and feature-flag tests."""

import hashlib
import json
from uuid import uuid4

import pytest

from app import postgres_workspace as workspace
from app.models import ApplicantProfile
from app.fsw import FSWDetails

from test_postgres_assessments import (
    ADMIN_A,
    CASE_ID,
    TENANT_A,
    FakeAdapter,
    add_case,
)


def fingerprint(profile, fsw):
    normalized = {
        "profile": ApplicantProfile.model_validate(
            profile
        ).model_dump(mode="json"),
        "fsw": FSWDetails.model_validate(
            fsw
        ).model_dump(mode="json"),
    }
    return hashlib.sha256(
        json.dumps(normalized, sort_keys=True).encode()
    ).hexdigest()


@pytest.fixture
def populated_manager(monkeypatch):
    fake = FakeAdapter()

    profile = {
        "applicant_id": "fictional-sprint24c-applicant",
        "consent_to_process": True,
    }
    fsw = {}

    add_case(fake, TENANT_A, profile, fsw)

    current_hash = fingerprint(profile, fsw)

    snapshots = [
        {
            "created_at": "2026-12-22T10:00:00Z",
            "input_sha256": current_hash,
            "marker": "current-record",
        },
        {
            "created_at": "2026-12-22T09:00:00Z",
            "input_sha256": "0" * 64,
            "marker": "stale-record",
        },
        {
            "created_at": "2026-12-22T08:00:00Z",
            "marker": "unknown-record",
        },
    ]

    for snapshot in snapshots:
        assessment_id = str(uuid4())
        fake.conn.assessments[
            (TENANT_A, assessment_id)
        ] = (CASE_ID, snapshot)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED",
        "1",
    )
    monkeypatch.setattr(
        workspace, "manager_provider", lambda: fake
    )

    def forbidden_adapter():
        raise AssertionError(
            "Manager mode must not use the legacy adapter"
        )

    monkeypatch.setattr(
        workspace, "adapter", forbidden_adapter
    )

    return fake


def test_populated_manager_assessment_freshness(populated_manager):
    result = workspace.list_postgres_assessments(
        CASE_ID,
        identity=ADMIN_A,
    )

    items = result["items"]
    assert len(items) == 3

    by_marker = {
        item["marker"]: item for item in items
    }

    assert by_marker["current-record"]["freshness"] == "current"
    assert by_marker["stale-record"]["freshness"] == "stale"
    assert by_marker["unknown-record"]["freshness"] == "unknown"

    for item in items:
        assert item["case_id"] == CASE_ID
        assert item["current_case_version"] == 2
        assert item["id"]
        assert item["created_at"]


def test_legacy_flag_off_uses_original_adapter(monkeypatch):
    fake = FakeAdapter()

    add_case(
        fake,
        TENANT_A,
        {
            "applicant_id": "fictional-legacy-applicant",
            "consent_to_process": True,
        },
        {},
    )

    monkeypatch.delenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED",
        raising=False,
    )

    monkeypatch.setattr(
        workspace, "adapter", lambda: fake
    )

    def forbidden_manager():
        raise AssertionError(
            "Disabled manager flag must not invoke manager_provider"
        )

    monkeypatch.setattr(
        workspace, "manager_provider", forbidden_manager
    )

    result = workspace.list_postgres_assessments(
        CASE_ID,
        identity=ADMIN_A,
    )

    assert result == {"items": []}
