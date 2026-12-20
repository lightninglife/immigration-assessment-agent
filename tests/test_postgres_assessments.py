"""Sprint 15B: PostgreSQL assessment endpoint behavior.

All database interactions are simulated; no live PostgreSQL required.
"""

from contextlib import contextmanager
from uuid import UUID

import pytest
from fastapi import HTTPException

from app import postgres_workspace as workspace


CASE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"

ADMIN_A = {
    "id": "admin-a",
    "role": "admin",
    "tenant_id": TENANT_A,
}

ADMIN_B = {
    "id": "admin-b",
    "role": "admin",
    "tenant_id": TENANT_B,
}


class FakeResult:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self):
        self.cases = {}
        self.assessments = {}
        self.tenant = None
        self.fail_insert = False

    def execute(self, sql, params=None):
        if "FROM tenant_app.cases" in sql:
            case_id = str(params[0])
            case = self.cases.get((self.tenant, case_id))
            return FakeResult(row=case)

        if "INSERT INTO tenant_app.assessments" in sql:
            if self.fail_insert:
                raise RuntimeError("Simulated database failure")

            tenant_id, assessment_id, case_id, payload = params
            import json

            self.assessments[
                (tenant_id, assessment_id)
            ] = (case_id, json.loads(payload))

            return FakeResult()

        if "FROM tenant_app.assessments" in sql:
            if len(params) == 2:
                assessment_id, case_id = map(str, params)
                stored = self.assessments.get(
                    (self.tenant, assessment_id)
                )

                if stored is None or stored[0] != case_id:
                    return FakeResult(row=None)

                return FakeResult(row=(stored[1],))

            case_id = str(params[0])

            rows = [
                (UUID(assessment_id), snapshot)
                for (tenant_id, assessment_id), (
                    stored_case_id,
                    snapshot,
                ) in self.assessments.items()
                if tenant_id == self.tenant
                and stored_case_id == case_id
            ]

            return FakeResult(rows=rows)

        raise AssertionError(f"Unexpected SQL: {sql}")


class FakeAdapter:
    def __init__(self):
        self.conn = FakeConnection()

    @contextmanager
    def tenant_transaction(self, tenant):
        assert self.conn.tenant is None
        self.conn.tenant = tenant

        before = dict(self.conn.assessments)

        try:
            yield self.conn
        except Exception:
            self.conn.assessments = before
            raise
        finally:
            self.conn.tenant = None


@pytest.fixture
def fake_adapter(monkeypatch):
    fake = FakeAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)
    return fake


def add_case(fake, tenant, profile, fsw, owner="admin-a"):
    from datetime import datetime, timezone

    # Legacy tests used empty profiles before consent enforcement.
    # Give those fixtures valid fictional applicant consent.
    if profile == {}:
        profile = {
            "applicant_id": "fictional-postgres-test-applicant",
            "consent_to_process": True,
        }

    now = datetime.now(timezone.utc)

    fake.conn.cases[(tenant, CASE_ID)] = (
        UUID(CASE_ID),
        2,
        now,
        now,
        profile,
        fsw,
        owner,
        None,
    )


def test_assessment_history_starts_empty(fake_adapter):
    add_case(
        fake_adapter,
        TENANT_A,
        {
            "applicant_id": "fictional-legacy-case",
            "consent_to_process": True,
        },
        {},
    )

    response = workspace.list_postgres_assessments(
        CASE_ID,
        identity=ADMIN_A,
    )

    assert response == {"items": []}
    assert fake_adapter.conn.tenant is None


def test_cross_tenant_assessment_history_hidden(fake_adapter):
    add_case(fake_adapter, TENANT_A, {}, {})

    with pytest.raises(HTTPException) as error:
        workspace.list_postgres_assessments(
            CASE_ID,
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404
    assert fake_adapter.conn.tenant is None


def test_invalid_case_id_returns_404(fake_adapter):
    with pytest.raises(HTTPException) as error:
        workspace.list_postgres_assessments(
            "not-a-uuid",
            identity=ADMIN_A,
        )

    assert error.value.status_code == 404


def test_history_returns_stored_snapshot(fake_adapter):
    add_case(
        fake_adapter,
        TENANT_A,
        {
            "applicant_id": "fictional-legacy-case",
            "consent_to_process": True,
        },
        {},
    )

    assessment_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

    fake_adapter.conn.assessments[
        (TENANT_A, assessment_id)
    ] = (
        CASE_ID,
        {
            "created_at": "2026-12-18T00:00:00+00:00",
            "case_version": 2,
            "ruleset": "test-ruleset",
            "assessment": {"overall_status": "review_required"},
        },
    )

    response = workspace.list_postgres_assessments(
        CASE_ID,
        identity=ADMIN_A,
    )

    assert len(response["items"]) == 1
    assert response["items"][0]["id"] == assessment_id
    assert response["items"][0]["case_id"] == CASE_ID
    assert response["items"][0]["case_version"] == 2
    assert response["items"][0]["ruleset"] == "test-ruleset"


def test_failed_assessment_creation_rolls_back(fake_adapter, monkeypatch):
    from types import SimpleNamespace

    add_case(fake_adapter, TENANT_A, {}, {})

    monkeypatch.setattr(
        workspace.ApplicantProfile,
        "model_validate",
        lambda value: SimpleNamespace(
            model_dump=lambda mode: {"applicant_id": "fictional"}
        ),
    )

    monkeypatch.setattr(
        workspace.FSWDetails,
        "model_validate",
        lambda value: SimpleNamespace(
            model_dump=lambda mode: {}
        ),
    )

    monkeypatch.setattr(
        workspace,
        "require_consent",
        lambda profile: None,
    )

    monkeypatch.setattr(
        workspace,
        "assess_all",
        lambda request: SimpleNamespace(
            ruleset="test-ruleset",
            model_dump=lambda mode: {
                "audit": {},
                "programs": {},
                "overall_status": "review_required",
            },
        ),
    )

    monkeypatch.setattr(
        workspace,
        "UnifiedRequest",
        lambda profile, fsw: SimpleNamespace(
            profile=profile,
            fsw=fsw,
        ),
    )

    fake_adapter.conn.fail_insert = True

    with pytest.raises(RuntimeError, match="Simulated database failure"):
        workspace.create_postgres_assessment(
            CASE_ID,
            identity=ADMIN_A,
        )

    assert fake_adapter.conn.assessments == {}
    assert fake_adapter.conn.tenant is None


def test_successful_assessment_creation(fake_adapter, monkeypatch):
    from types import SimpleNamespace
    import hashlib
    import json

    add_case(fake_adapter, TENANT_A, {}, {})

    profile_data = {"applicant_id": "fictional-test-applicant"}
    fsw_data = {"test": "fictional"}

    monkeypatch.setattr(
        workspace.ApplicantProfile,
        "model_validate",
        lambda value: SimpleNamespace(
            model_dump=lambda mode: profile_data
        ),
    )

    monkeypatch.setattr(
        workspace.FSWDetails,
        "model_validate",
        lambda value: SimpleNamespace(
            model_dump=lambda mode: fsw_data
        ),
    )

    monkeypatch.setattr(
        workspace,
        "require_consent",
        lambda profile: None,
    )

    monkeypatch.setattr(
        workspace,
        "UnifiedRequest",
        lambda profile, fsw: SimpleNamespace(
            profile=profile,
            fsw=fsw,
        ),
    )

    monkeypatch.setattr(
        workspace,
        "assess_all",
        lambda request: SimpleNamespace(
            ruleset="test-ruleset",
            model_dump=lambda mode: {
                "audit": {},
                "programs": {
                    "CEC": {"audit": {}},
                    "FSW": {"audit": {}},
                },
                "overall_status": "review_required",
            },
        ),
    )

    response = workspace.create_postgres_assessment(
        CASE_ID,
        identity=ADMIN_A,
    )

    assessment_id = response["id"]

    assert str(UUID(assessment_id)) == assessment_id
    assert response["case_id"] == CASE_ID
    assert response["case_version"] == 2
    assert response["ruleset"] == "test-ruleset"
    assert response["assessment"]["overall_status"] == "review_required"

    expected_hash = hashlib.sha256(
        json.dumps(
            {"profile": profile_data, "fsw": fsw_data},
            sort_keys=True,
        ).encode()
    ).hexdigest()

    assert response["input_sha256"] == expected_hash

    stored_case_id, snapshot = fake_adapter.conn.assessments[
        (TENANT_A, assessment_id)
    ]

    assert stored_case_id == CASE_ID
    assert snapshot["input_sha256"] == expected_hash
    assert snapshot["case_version"] == 2

    assert (
        snapshot["assessment"]["audit"]["persistence"]
        == "postgres_assessment_snapshot_stored"
    )

    assert (
        snapshot["assessment"]["programs"]["CEC"]["audit"]["persistence"]
        == "embedded_in_postgres_assessment_snapshot"
    )

    assert fake_adapter.conn.tenant is None


def test_sprint21b_postgres_assessment_freshness(fake_adapter):
    import hashlib
    import json

    profile = {
        "applicant_id": "fictional-pg-freshness",
        "consent_to_process": True,
    }
    fsw = {}

    add_case(fake_adapter, TENANT_A, profile, fsw)

    current_hash = hashlib.sha256(
        json.dumps(
            {
                "profile": workspace.ApplicantProfile.model_validate(
                    profile
                ).model_dump(mode="json"),
                "fsw": workspace.FSWDetails.model_validate(
                    fsw
                ).model_dump(mode="json"),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()

    ids = [
        "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
    ]

    for assessment_id, fingerprint in zip(
        ids, [current_hash, "different-fingerprint", None]
    ):
        snapshot = {
            "created_at": "2026-12-19T00:00:00+00:00",
            "case_version": 2,
            "assessment": {"overall_status": "review_required"},
        }
        if fingerprint is not None:
            snapshot["input_sha256"] = fingerprint

        fake_adapter.conn.assessments[
            (TENANT_A, assessment_id)
        ] = (CASE_ID, snapshot)

    response = workspace.list_postgres_assessments(
        CASE_ID,
        identity=ADMIN_A,
    )

    items = {item["id"]: item for item in response["items"]}

    assert items[ids[0]]["freshness"] == "current"
    assert items[ids[1]]["freshness"] == "stale"
    assert items[ids[2]]["freshness"] == "unknown"

    assert all(
        item["current_case_version"] == 2
        for item in items.values()
    )

    with pytest.raises(HTTPException) as error:
        workspace.list_postgres_assessments(
            CASE_ID,
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404
