"""Sprint 22F: PostgreSQL consent-withdrawal behavior.

Uses a simulated tenant-scoped adapter; no live PostgreSQL required.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID

from app import postgres_workspace as workspace
from tests.test_postgres_assessments import (
    ADMIN_A,
    CASE_ID,
    TENANT_A,
    FakeConnection,
    FakeResult,
)


class ConsentConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.actor_id = None
        self.withdrawn = {}

    def execute(self, sql, params=None):
        if "set_config('app.actor_id'" in sql:
            self.actor_id = params[0]
            return FakeResult()

        if "UPDATE tenant_app.cases" in sql and "consent_withdrawn_at" in sql:
            profile_json, timestamp, actor, _, case_id = params
            key = (self.tenant, str(case_id))
            if key in self.withdrawn:
                return FakeResult(row=None)

            import json

            old = self.cases[key]
            profile = json.loads(profile_json)
            self.cases[key] = (
                old[0],
                old[1] + 1,
                old[2],
                timestamp,
                profile,
                old[5],
                old[6],
                timestamp,
            )
            self.withdrawn[key] = (timestamp, actor)
            return FakeResult(row=(old[1] + 1,))

        return super().execute(sql, params)


class ConsentAdapter:
    def __init__(self):
        self.conn = ConsentConnection()

    @contextmanager
    def tenant_transaction(self, tenant):
        import copy

        assert self.conn.tenant is None
        before_cases = copy.deepcopy(self.conn.cases)
        before_withdrawn = copy.deepcopy(self.conn.withdrawn)

        self.conn.tenant = tenant
        try:
            yield self.conn
        except Exception:
            self.conn.cases = before_cases
            self.conn.withdrawn = before_withdrawn
            raise
        finally:
            self.conn.tenant = None
            self.conn.actor_id = None


def test_postgres_consent_withdrawal(monkeypatch):
    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        1,
        now,
        now,
        {
            "applicant_id": "fictional-postgres-consent",
            "consent_to_process": True,
        },
        {},
        ADMIN_A["id"],
        None,
    )

    response = workspace.withdraw_postgres_case_consent(
        CASE_ID,
        workspace.ConsentWithdrawalRequest(expected_version=1),
        identity=ADMIN_A,
    )

    assert response["case_id"] == CASE_ID
    assert response["version"] == 2
    assert response["consent_withdrawn_by"] == ADMIN_A["id"]
    assert fake.conn.cases[(TENANT_A, CASE_ID)][4]["consent_to_process"] is False
    assert fake.conn.actor_id is None


def test_postgres_other_tenant_cannot_withdraw_consent(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from tests.test_postgres_assessments import ADMIN_B

    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    original_profile = {
        "applicant_id": "fictional-tenant-a-consent",
        "consent_to_process": True,
    }

    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        1,
        now,
        now,
        original_profile.copy(),
        {},
        ADMIN_A["id"],
        None,
    )

    with pytest.raises(HTTPException) as error:
        workspace.withdraw_postgres_case_consent(
            CASE_ID,
            workspace.ConsentWithdrawalRequest(expected_version=1),
            identity=ADMIN_B,
        )

    assert error.value.status_code == 404

    stored = fake.conn.cases[(TENANT_A, CASE_ID)]
    assert stored[1] == 1
    assert stored[4]["consent_to_process"] is True
    assert fake.conn.withdrawn == {}
    assert fake.conn.tenant is None
    assert fake.conn.actor_id is None


def test_postgres_consent_withdrawal_rejects_stale_version(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        2,
        now,
        now,
        {
            "applicant_id": "fictional-stale-consent",
            "consent_to_process": True,
        },
        {},
        ADMIN_A["id"],
        None,
    )

    with pytest.raises(HTTPException) as error:
        workspace.withdraw_postgres_case_consent(
            CASE_ID,
            workspace.ConsentWithdrawalRequest(expected_version=1),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert "Stale version" in str(error.value.detail)

    stored = fake.conn.cases[(TENANT_A, CASE_ID)]
    assert stored[1] == 2
    assert stored[4]["consent_to_process"] is True
    assert fake.conn.withdrawn == {}
    assert fake.conn.tenant is None


def test_postgres_consent_cannot_be_withdrawn_twice(monkeypatch):
    import pytest
    from fastapi import HTTPException

    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        1,
        now,
        now,
        {
            "applicant_id": "fictional-duplicate-consent",
            "consent_to_process": True,
        },
        {},
        ADMIN_A["id"],
        None,
    )

    first = workspace.withdraw_postgres_case_consent(
        CASE_ID,
        workspace.ConsentWithdrawalRequest(expected_version=1),
        identity=ADMIN_A,
    )

    assert first["version"] == 2

    with pytest.raises(HTTPException) as error:
        workspace.withdraw_postgres_case_consent(
            CASE_ID,
            workspace.ConsentWithdrawalRequest(expected_version=2),
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409

    stored = fake.conn.cases[(TENANT_A, CASE_ID)]
    assert stored[1] == 2
    assert stored[4]["consent_to_process"] is False

    assert len(fake.conn.withdrawn) == 1
    assert fake.conn.tenant is None
    assert fake.conn.actor_id is None


def test_postgres_consent_withdrawal_rolls_back_on_audit_failure(monkeypatch):
    import pytest

    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        1,
        now,
        now,
        {
            "applicant_id": "fictional-audit-rollback",
            "consent_to_process": True,
        },
        {},
        ADMIN_A["id"],
        None,
    )

    original_execute = fake.conn.execute

    def failing_execute(sql, params=None):
        if "UPDATE tenant_app.cases" in sql and "consent_withdrawn_at" in sql:
            original_execute(sql, params)
            raise RuntimeError("Simulated PostgreSQL audit trigger failure")
        return original_execute(sql, params)

    monkeypatch.setattr(fake.conn, "execute", failing_execute)

    with pytest.raises(RuntimeError, match="audit trigger failure"):
        workspace.withdraw_postgres_case_consent(
            CASE_ID,
            workspace.ConsentWithdrawalRequest(expected_version=1),
            identity=ADMIN_A,
        )

    stored = fake.conn.cases[(TENANT_A, CASE_ID)]
    assert stored[1] == 1
    assert stored[4]["consent_to_process"] is True
    assert fake.conn.withdrawn == {}
    assert fake.conn.tenant is None
    assert fake.conn.actor_id is None


def test_postgres_ordinary_update_cannot_reactivate_withdrawn_consent(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.models import ApplicantProfile
    from app.workspace import CaseUpdate

    fake = ConsentAdapter()
    monkeypatch.setattr(workspace, "adapter", lambda: fake)

    now = datetime.now(timezone.utc)
    fake.conn.cases[(TENANT_A, CASE_ID)] = (
        UUID(CASE_ID),
        2,
        now,
        now,
        {
            "applicant_id": "fictional-reactivation-blocked",
            "consent_to_process": False,
        },
        {},
        ADMIN_A["id"],
        now,
    )

    update = CaseUpdate(
        expected_version=2,
        profile=ApplicantProfile(
            applicant_id="fictional-reactivation-blocked",
            consent_to_process=True,
        ),
    )

    with pytest.raises(HTTPException) as error:
        workspace.update_case(
            CASE_ID,
            update,
            identity=ADMIN_A,
        )

    assert error.value.status_code == 409
    assert "Consent withdrawn" in str(error.value.detail)

    stored = fake.conn.cases[(TENANT_A, CASE_ID)]
    assert stored[1] == 2
    assert stored[4]["consent_to_process"] is False
    assert fake.conn.tenant is None
