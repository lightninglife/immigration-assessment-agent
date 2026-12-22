"""Sprint 24C: manager-backed assessment HTTP isolation."""

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace
from app.security import require_identity
from test_sprint23b_live_manager import manager


TENANTS = {
    "a": "11111111-1111-4111-8111-111111111111",
    "b": "22222222-2222-4222-8222-222222222222",
}

CASES = {
    "a": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "b": "bbbbbbbb-bbbb-4bbb-8bb2-bbbbbbbbbbbb",
}

# Use the actual Sprint 23B fictional case UUID.
CASES["b"] = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def identity(suffix, role="admin"):
    return {
        "id": f"fictional-{role}-{suffix}",
        "tenant_id": TENANTS[suffix],
        "role": role,
    }


def url(case_id):
    return f"/v1/postgres-pilot/cases/{case_id}/assessments"


@pytest.fixture(autouse=True)
def setup(monkeypatch, manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live PostgreSQL tests disabled")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED", "1"
    )
    monkeypatch.setattr(
        postgres_workspace, "manager_provider", lambda: manager
    )

    def forbidden_adapter():
        raise AssertionError("Legacy adapter must not be called")

    monkeypatch.setattr(
        postgres_workspace, "adapter", forbidden_adapter
    )

    previous = dict(app.dependency_overrides)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_admin_can_list_own_assessments(suffix):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(url(CASES[suffix]))

    assert response.status_code == 200, response.text
    assert isinstance(response.json()["items"], list)


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_cross_tenant_assessment_reads_return_404(suffix):
    other = "b" if suffix == "a" else "a"

    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix)
    )

    with TestClient(app) as client:
        response = client.get(url(CASES[other]))

    assert response.status_code == 404, response.text


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_reviewer_cannot_read_unowned_assessments(suffix):
    app.dependency_overrides[require_identity] = (
        lambda: identity(suffix, role="reviewer")
    )

    with TestClient(app) as client:
        response = client.get(url(CASES[suffix]))

    assert response.status_code == 404, response.text


def test_unknown_tenant_fails_closed():
    app.dependency_overrides[require_identity] = lambda: {
        "id": "fictional-unknown-admin",
        "tenant_id": "33333333-3333-4333-8333-333333333333",
        "role": "admin",
    }

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(url(CASES["a"]))

    assert response.status_code == 500
    assert "Unknown tenant" not in response.text


def test_manager_failure_does_not_fallback(monkeypatch):
    def unavailable():
        raise RuntimeError("Fictional manager unavailable")

    monkeypatch.setattr(
        postgres_workspace, "manager_provider", unavailable
    )

    app.dependency_overrides[require_identity] = (
        lambda: identity("a")
    )

    with TestClient(app) as client:
        with pytest.raises(
            RuntimeError, match="Fictional manager unavailable"
        ):
            client.get(url(CASES["a"]))
