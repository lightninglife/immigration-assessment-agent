"""Sprint 23B: FastAPI manager shutdown contract."""

from fastapi.testclient import TestClient

from app.main import app
from app import postgres_workspace


def test_shutdown_without_manager_is_safe(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_PG_PILOT_ENABLED", "1")

    postgres_workspace.shutdown_manager_provider()

    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200

    assert postgres_workspace._manager_instance[0] is None


def test_shutdown_closes_configured_manager(
    monkeypatch, tmp_path
):
    import json

    tenant = "11111111-1111-4111-8111-111111111111"

    config = tmp_path / "credentials.json"
    config.write_text(json.dumps({
        tenant: {
            "host": "127.0.0.1",
            "port": 55432,
            "dbname": "immigration_lab",
            "user": "sprint22q_tenant_a",
            "password": "fictional-test-password",
        }
    }))
    config.chmod(0o600)

    monkeypatch.setenv("IMMIGRATION_PG_PILOT_ENABLED", "1")
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(config),
    )

    postgres_workspace.shutdown_manager_provider()
    manager = postgres_workspace.manager_provider()

    assert postgres_workspace._manager_instance[0] is manager

    with TestClient(app) as client:
        assert postgres_workspace._manager_instance[0] is manager

        response = client.get("/health")
        assert response.status_code == 200

        assert postgres_workspace._manager_instance[0] is manager

    assert postgres_workspace._manager_instance[0] is None
    assert manager.capacity_snapshot()["closed"] is True


def test_shutdown_failure_clears_cached_state(monkeypatch):
    import pytest
    from app import postgres_workspace

    class FailingManager:
        def close(self):
            raise RuntimeError("fictional pool close failure")

    failing = FailingManager()

    postgres_workspace.shutdown_manager_provider()

    monkeypatch.setattr(
        postgres_workspace,
        "_manager_shutdown_failed",
        [False],
    )

    monkeypatch.setitem(
        postgres_workspace.__dict__,
        "_manager_instance",
        [failing],
    )

    monkeypatch.setitem(
        postgres_workspace.__dict__,
        "_manager_config_path",
        ["/tmp/fictional-manager-config"],
    )

    with pytest.raises(
        RuntimeError,
        match="fictional pool close failure",
    ):
        postgres_workspace.shutdown_manager_provider()

    assert postgres_workspace._manager_instance[0] is failing
    assert postgres_workspace._manager_config_path[0] is not None
    assert postgres_workspace._manager_shutdown_failed[0] is True
