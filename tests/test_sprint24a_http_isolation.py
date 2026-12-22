"""Sprint 24A: HTTP tenant-context isolation contracts.

Fictional identities only. PostgreSQL access is simulated.
"""

from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace
from app.security import (
    create_user,
    provision_tenant,
    require_identity,
)
from app.postgres_adapter import validated_tenant_id


PASSWORD = "fictional-password-24a-long"
BASE = "/v1/postgres-pilot"


class RecordingAdapter:
    def __init__(self):
        self.tenants = []
        self.queries = []

    @contextmanager
    def tenant_transaction(self, tenant):
        self.tenants.append(tenant)
        yield self

    def execute(self, sql, params=()):
        self.queries.append((sql, params))
        return self

    def fetchall(self):
        return []


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "sprint24a.sqlite3"),
    )

    previous = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)

    fake = RecordingAdapter()
    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        lambda: fake,
    )

    create_user(
        "fictional_24a_admin_a",
        PASSWORD,
        "admin",
        bootstrap=True,
    )

    tenant_b, _ = provision_tenant(
        "Fictional Firm B",
        "fictional_24a_admin_b",
        PASSWORD,
    )

    client = TestClient(app)

    def login(username):
        response = client.post(
            "/v1/auth/login",
            json={
                "username": username,
                "password": PASSWORD,
            },
        )
        assert response.status_code == 200, response.text
        return {
            "Authorization":
                "Bearer " + response.json()["access_token"]
        }

    try:
        yield client, fake, login(
            "fictional_24a_admin_a"
        ), login("fictional_24a_admin_b"), tenant_b
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_http_tenant_context_comes_from_authenticated_session(
    environment,
):
    client, fake, headers_a, headers_b, tenant_b = environment

    forged_tenant = str(uuid4())

    response = client.get(
        BASE + "/cases",
        headers=headers_a,
        params={"tenant_id": forged_tenant},
    )

    assert response.status_code == 200
    assert response.json()["items"] == []

    assert fake.tenants == [
        validated_tenant_id("legacy-default")
    ]

    fake.tenants.clear()

    response = client.get(
        BASE + "/cases",
        headers=headers_b,
        params={"tenant_id": forged_tenant},
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert fake.tenants == [validated_tenant_id(tenant_b)]
    assert forged_tenant not in fake.tenants


def test_unauthenticated_request_never_reaches_database(
    environment,
):
    client, fake, _, _, _ = environment

    response = client.get(BASE + "/cases")

    assert response.status_code == 401
    assert fake.tenants == []
    assert fake.queries == []


def test_invalid_bearer_token_never_reaches_database(
    environment,
):
    client, fake, _, _, _ = environment

    response = client.get(
        BASE + "/cases",
        headers={
            "Authorization": "Bearer fictional-invalid-token"
        },
    )

    assert response.status_code == 401
    assert fake.tenants == []
    assert fake.queries == []


def test_foreign_case_denied_before_related_record_lookup(
    environment, monkeypatch
):
    from fastapi import HTTPException

    client, fake, headers_a, _, _ = environment
    foreign_case = str(uuid4())
    foreign_document = str(uuid4())
    foreign_assessment = str(uuid4())

    def deny_foreign_case(conn, case_id, identity, lock=False):
        assert case_id == foreign_case
        raise HTTPException(404, "Case not found")

    monkeypatch.setattr(
        postgres_workspace,
        "_visible_case",
        deny_foreign_case,
    )

    requests = [
        (
            "get",
            f"{BASE}/cases/{foreign_case}",
        ),
        (
            "get",
            f"{BASE}/cases/{foreign_case}/documents",
        ),
        (
            "get",
            f"{BASE}/cases/{foreign_case}/assessments",
        ),
        (
            "get",
            f"{BASE}/cases/{foreign_case}/assessments/"
            f"{foreign_assessment}/explanation",
        ),
    ]

    for method, url in requests:
        before = len(fake.queries)

        response = getattr(client, method)(
            url,
            headers=headers_a,
        )

        assert response.status_code == 404, response.text
        assert response.json()["detail"] == "Case not found"
        assert len(fake.queries) == before

    assert fake.tenants == [
        validated_tenant_id("legacy-default")
    ] * len(requests)


def test_real_visible_case_rejects_foreign_case():
    from fastapi import HTTPException

    own_tenant = str(uuid4())
    foreign_tenant = str(uuid4())
    foreign_case = str(uuid4())
    user_id = str(uuid4())

    class TenantAwareConnection:
        def __init__(self):
            self.tenant = own_tenant
            self.records = {
                foreign_case: {
                    "tenant_id": foreign_tenant,
                    "owner_id": user_id,
                }
            }
            self.calls = []

        def execute(self, sql, params):
            self.calls.append((sql, params))
            self.params = params
            return self

        def fetchone(self):
            case_id = self.params[0]
            record = self.records.get(case_id)

            if record is None:
                return None

            if record["tenant_id"] != self.tenant:
                return None

            return (
                case_id,
                1,
                None,
                None,
                {},
                {},
                record["owner_id"],
                None,
            )

    conn = TenantAwareConnection()

    identity = {
        "id": user_id,
        "role": "admin",
        "tenant_id": own_tenant,
    }

    with pytest.raises(HTTPException) as error:
        postgres_workspace._visible_case(
            conn,
            foreign_case,
            identity,
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Case not found"
    assert len(conn.calls) == 1

    sql, params = conn.calls[0]

    assert "FROM tenant_app.cases" in sql
    assert params[0] == foreign_case
