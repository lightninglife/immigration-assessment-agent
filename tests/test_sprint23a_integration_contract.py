"""Sprint 23A: read-only manager integration contract.

Fictional-data laboratory tests only.
"""

from contextlib import contextmanager

import pytest

from app import postgres_workspace


TENANT = "11111111-1111-4111-8111-111111111111"


class FakeConnection:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return self

    def fetchall(self):
        return []


class FakeTransactionProvider:
    def __init__(self):
        self.tenants = []
        self.connection = FakeConnection()

    @contextmanager
    def tenant_transaction(self, tenant):
        self.tenants.append(tenant)
        yield self.connection


def test_default_case_list_uses_existing_adapter(monkeypatch):
    legacy = FakeTransactionProvider()

    monkeypatch.delenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED",
        raising=False,
    )
    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        lambda: legacy,
    )

    result = postgres_workspace.list_cases(
        limit=50,
        offset=0,
        identity={
            "id": "fictional-user",
            "tenant_id": TENANT,
            "role": "admin",
        },
    )

    assert result["items"] == []
    assert legacy.tenants == [TENANT]


def test_manager_case_list_requires_explicit_opt_in(monkeypatch):
    legacy = FakeTransactionProvider()
    manager = FakeTransactionProvider()

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED",
        "1",
    )
    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        lambda: legacy,
    )
    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
        raising=False,
    )

    result = postgres_workspace.list_cases(
        limit=50,
        offset=0,
        identity={
            "id": "fictional-user",
            "tenant_id": TENANT,
            "role": "admin",
        },
    )

    assert result["items"] == []
    assert manager.tenants == [TENANT]
    assert legacy.tenants == []


def test_manager_case_list_uses_verified_tenant_not_client_input(
    monkeypatch,
):
    manager = FakeTransactionProvider()

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED",
        "1",
    )
    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: manager,
        raising=False,
    )

    postgres_workspace.list_cases(
        limit=10,
        offset=0,
        identity={
            "id": "fictional-user",
            "tenant_id": TENANT,
            "role": "reviewer",
        },
    )

    assert manager.tenants == [TENANT]


def test_manager_failure_does_not_fallback_to_legacy(monkeypatch):
    legacy = FakeTransactionProvider()

    class FailingProvider:
        @contextmanager
        def tenant_transaction(self, tenant):
            raise RuntimeError("Fictional manager unavailable")
            yield

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED",
        "1",
    )
    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        lambda: legacy,
    )
    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: FailingProvider(),
        raising=False,
    )

    with pytest.raises(
        RuntimeError,
        match="Fictional manager unavailable",
    ):
        postgres_workspace.list_cases(
            limit=10,
            offset=0,
            identity={
                "id": "fictional-user",
                "tenant_id": TENANT,
                "role": "admin",
            },
        )

    assert legacy.tenants == []


def test_manager_opt_in_without_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        raising=False,
    )
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1"
    )

    def legacy_must_not_be_used():
        raise AssertionError("Legacy adapter fallback is forbidden")

    monkeypatch.setattr(
        postgres_workspace, "adapter", legacy_must_not_be_used
    )

    with pytest.raises(
        RuntimeError,
        match="tenant manager provider is not configured",
    ):
        postgres_workspace.list_cases(
            limit=10,
            offset=0,
            identity={
                "id": "fictional-admin",
                "tenant_id": TENANT,
                "role": "admin",
            },
        )


def test_http_case_list_requires_authentication():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity

    paths = app.openapi()["paths"]
    assert (
        "/v1/postgres-pilot/cases" in paths
        and "get" in paths["/v1/postgres-pilot/cases"]
    ), "Run this test with IMMIGRATION_PG_PILOT_ENABLED=1"

    previous = app.dependency_overrides.pop(require_identity, None)

    try:
        client = TestClient(app)
        response = client.get("/v1/postgres-pilot/cases")

        assert response.status_code == 401
    finally:
        if previous is not None:
            app.dependency_overrides[require_identity] = previous


def test_http_manager_failure_does_not_use_legacy(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.security import require_identity

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1"
    )

    legacy = FakeTransactionProvider()

    monkeypatch.setattr(
        postgres_workspace,
        "adapter",
        lambda: legacy,
    )

    monkeypatch.setattr(
        postgres_workspace,
        "manager_provider",
        lambda: (_ for _ in ()).throw(
            RuntimeError("Fictional manager unavailable")
        ),
    )

    previous = app.dependency_overrides.get(require_identity)
    app.dependency_overrides[require_identity] = lambda: {
        "id": "fictional-admin",
        "tenant_id": TENANT,
        "role": "admin",
    }

    try:
        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/v1/postgres-pilot/cases")

        assert response.status_code == 500
        assert legacy.tenants == []
        assert "Fictional manager unavailable" not in response.text
    finally:
        if previous is None:
            app.dependency_overrides.pop(require_identity, None)
        else:
            app.dependency_overrides[require_identity] = previous


def test_write_routes_remain_on_legacy_adapter():
    from pathlib import Path
    import ast

    source = Path(postgres_workspace.__file__).read_text()
    module = ast.parse(source)

    selector_users = []

    for node in ast.walk(module):
        if not isinstance(node, ast.FunctionDef):
            continue

        if any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "_case_list_provider"
            for call in ast.walk(node)
        ):
            selector_users.append(node.name)

    assert selector_users == ["list_cases"]
