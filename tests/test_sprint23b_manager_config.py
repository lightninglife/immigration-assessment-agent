"""Sprint 23B: explicit manager configuration contract."""

import json

import pytest

from app import postgres_workspace


TENANT = "11111111-1111-4111-8111-111111111111"


def test_missing_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        raising=False,
    )

    with pytest.raises(RuntimeError, match="not configured"):
        postgres_workspace.manager_provider()


def test_invalid_configuration_fails_closed(
    monkeypatch, tmp_path
):
    path = tmp_path / "credentials.json"
    path.write_text("{invalid json")
    path.chmod(0o600)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path),
    )

    with pytest.raises(
        (RuntimeError, ValueError),
        match="configuration|credentials",
    ):
        postgres_workspace.manager_provider()


def test_explicit_configuration_creates_manager(
    monkeypatch, tmp_path
):
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({
        TENANT: {
            "host": "127.0.0.1",
            "port": 55432,
            "dbname": "immigration_lab",
            "user": "sprint22q_tenant_a",
            "password": "fictional-test-password",
        }
    }))
    path.chmod(0o600)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path),
    )

    manager = postgres_workspace.manager_provider()

    try:
        assert manager.credential_generation(TENANT) == 0
        assert manager.capacity_snapshot()["pool_count"] == 0
    finally:
        postgres_workspace.shutdown_manager_provider()


def test_manager_rejects_configuration_path_change(
    monkeypatch, tmp_path
):
    from app.tenant_connection_manager import TenantConnectionManager

    def create_config(filename):
        path = tmp_path / filename
        path.write_text(json.dumps({
            TENANT: {
                "host": "127.0.0.1",
                "port": 55432,
                "dbname": "immigration_lab",
                "user": "sprint22q_tenant_a",
                "password": "fictional-test-password",
            }
        }))
        path.chmod(0o600)
        return path

    first = create_config("first.json")
    second = create_config("second.json")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(first),
    )

    manager = postgres_workspace.manager_provider()

    try:
        assert isinstance(manager, TenantConnectionManager)

        monkeypatch.setenv(
            "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
            str(second),
        )

        with pytest.raises(
            RuntimeError,
            match="restart|configuration path",
        ):
            postgres_workspace.manager_provider()
    finally:
        postgres_workspace.shutdown_manager_provider()
