"""Sprint 24B: opt-in live HTTP case/document read security.

Disposable PostgreSQL laboratory; fictional data only.
"""

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace
from app.security import require_identity

# Reuse the existing disposable PostgreSQL manager fixture.
from test_sprint23b_live_manager import manager


TENANTS = {
    "a": "11111111-1111-4111-8111-111111111111",
    "b": "22222222-2222-4222-8222-222222222222",
}

CASES = {
    "a": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "b": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
}


@pytest.fixture(autouse=True)
def live_http_setup(monkeypatch, manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live PostgreSQL tests disabled")

    monkeypatch.setenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", "1")

    # Reuse the existing disposable PostgreSQL tenant manager.
    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
    )

    def forbidden_adapter():
        raise AssertionError("Legacy adapter must not be called")

    monkeypatch.setattr(
        postgres_workspace, "adapter", forbidden_adapter
    )

    previous = app.dependency_overrides.get(require_identity)
    yield
    if previous is None:
        app.dependency_overrides.pop(require_identity, None)
    else:
        app.dependency_overrides[require_identity] = previous


def identity(suffix, role="admin"):
    return {
        "id": f"fictional-{role}-{suffix}",
        "tenant_id": TENANTS[suffix],
        "role": role,
    }


def case_url(case_id):
    return f"/v1/postgres-pilot/cases/{case_id}"


def documents_url(case_id):
    return f"{case_url(case_id)}/documents"


def readiness_url(case_id):
    return f"{case_url(case_id)}/document-readiness"


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_admin_can_read_own_case(monkeypatch, suffix):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(case_url(CASES[suffix]))

    assert response.status_code == 200, response.text
    assert response.json()["id"] == CASES[suffix]


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_admin_can_list_own_documents(monkeypatch, suffix):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(documents_url(CASES[suffix]))

    assert response.status_code == 200, response.text
    assert (
        f"Sprint24B Fictional Document {suffix.upper()}"
        in response.text
    )


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_admin_can_read_document_readiness(monkeypatch, suffix):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(readiness_url(CASES[suffix]))

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("suffix", ["a", "b"])
@pytest.mark.parametrize(
    "url_factory",
    [case_url, documents_url, readiness_url],
)
def test_cross_tenant_reads_return_404(
    monkeypatch, suffix, url_factory
):
    other = "b" if suffix == "a" else "a"

    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(url_factory(CASES[other]))

    assert response.status_code == 404, response.text


@pytest.mark.parametrize("suffix", ["a", "b"])
@pytest.mark.parametrize(
    "url_factory",
    [case_url, documents_url, readiness_url],
)
def test_reviewer_cannot_read_unowned_case(
    monkeypatch, suffix, url_factory
):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix, role="reviewer")
    )

    with TestClient(app) as client:
        response = client.get(url_factory(CASES[suffix]))

    assert response.status_code == 404, response.text


def test_unknown_tenant_fails_closed():
    app.dependency_overrides[require_identity] = lambda: {
        "id": "fictional-unknown-admin",
        "tenant_id": "33333333-3333-4333-8333-333333333333",
        "role": "admin",
    }

    with TestClient(
        app, raise_server_exceptions=False
    ) as client:
        response = client.get(case_url(CASES["a"]))

    assert response.status_code == 500
    assert "Unknown tenant" not in response.text


@pytest.mark.parametrize(
    "url_factory",
    [case_url, documents_url, readiness_url],
)
def test_manager_failure_never_uses_legacy_adapter(
    monkeypatch, url_factory
):
    def manager_failure():
        raise RuntimeError("Fictional manager unavailable")

    def forbidden_legacy_adapter():
        raise AssertionError("Legacy adapter fallback attempted")

    monkeypatch.setattr(
        postgres_workspace, "manager_provider", manager_failure
    )
    monkeypatch.setattr(
        postgres_workspace, "adapter", forbidden_legacy_adapter
    )

    app.dependency_overrides[require_identity] = (
        lambda: identity("a", role="admin")
    )

    with TestClient(app) as client:
        with pytest.raises(
            RuntimeError, match="Fictional manager unavailable"
        ):
            client.get(url_factory(CASES["a"]))
