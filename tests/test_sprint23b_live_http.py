"""Sprint 23B: opt-in live FastAPI case-list tests."""

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace
from app.security import require_identity

# Reuse the existing fictional PostgreSQL tenant manager fixture.
from test_sprint23b_live_manager import manager


TENANTS = {
    "a": "11111111-1111-4111-8111-111111111111",
    "b": "22222222-2222-4222-8222-222222222222",
}


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_live_http_manager_case_list(monkeypatch, suffix, manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live PostgreSQL tests disabled")

    assert "get" in app.openapi()["paths"][
        "/v1/postgres-pilot/cases"
    ]

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1"
    )

    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
    )

    def forbidden_legacy_adapter():
        raise AssertionError("Legacy adapter must not be called")

    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        forbidden_legacy_adapter,
    )

    previous = app.dependency_overrides.get(require_identity)

    app.dependency_overrides[require_identity] = lambda: {
        "id": f"fictional-admin-{suffix}",
        "tenant_id": TENANTS[suffix],
        "role": "admin",
    }

    try:
        with TestClient(app) as client:
            response = client.get(
                "/v1/postgres-pilot/cases",
                params={"limit": 10, "offset": 0},
            )

        assert response.status_code == 200, response.text

        data = response.json()
        assert data["limit"] == 10
        assert data["offset"] == 0
        assert len(data["items"]) == 1
        assert data["items"][0]["applicant_id"] == (
            f"sprint23b-fictional-applicant-{suffix}"
        )
    finally:
        if previous is None:
            app.dependency_overrides.pop(
                require_identity, None
            )
        else:
            app.dependency_overrides[require_identity] = previous


def test_live_http_unknown_tenant_fails_closed(monkeypatch, manager):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live PostgreSQL tests disabled")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1"
    )

    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
    )

    def forbidden_legacy_adapter():
        raise AssertionError("Legacy adapter must not be called")

    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        forbidden_legacy_adapter,
    )

    previous = app.dependency_overrides.get(require_identity)

    app.dependency_overrides[require_identity] = lambda: {
        "id": "fictional-unknown-admin",
        "tenant_id": "33333333-3333-4333-8333-333333333333",
        "role": "admin",
    }

    try:
        with TestClient(
            app, raise_server_exceptions=False
        ) as client:
            response = client.get(
                "/v1/postgres-pilot/cases"
            )

        assert response.status_code == 500
        assert "Unknown tenant" not in response.text
    finally:
        if previous is None:
            app.dependency_overrides.pop(
                require_identity, None
            )
        else:
            app.dependency_overrides[require_identity] = previous


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_live_http_reviewer_cannot_list_unowned_cases(
    monkeypatch, suffix, manager
):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Live PostgreSQL tests disabled")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1"
    )

    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
    )

    def forbidden_legacy_adapter():
        raise AssertionError("Legacy adapter must not be called")

    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        forbidden_legacy_adapter,
    )

    previous = app.dependency_overrides.get(require_identity)

    app.dependency_overrides[require_identity] = lambda: {
        "id": f"fictional-reviewer-{suffix}",
        "tenant_id": TENANTS[suffix],
        "role": "reviewer",
    }

    try:
        with TestClient(app) as client:
            response = client.get(
                "/v1/postgres-pilot/cases",
                params={"limit": 10, "offset": 0},
            )

        assert response.status_code == 200, response.text
        assert response.json()["items"] == []

    finally:
        if previous is None:
            app.dependency_overrides.pop(
                require_identity, None
            )
        else:
            app.dependency_overrides[require_identity] = previous
