"""Sprint 23C: failed provider shutdown must retain diagnostics."""

import pytest

from app import postgres_workspace


def test_failed_shutdown_retains_manager_reference(monkeypatch):
    class FailingManager:
        def __init__(self):
            self.close_attempts = 0

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("fictional shutdown failure")

    manager = FailingManager()

    monkeypatch.setattr(
        postgres_workspace,
        "_manager_shutdown_failed",
        [False],
    )

    monkeypatch.setattr(
        postgres_workspace,
        "_manager_instance",
        [manager],
    )
    monkeypatch.setattr(
        postgres_workspace,
        "_manager_config_path",
        ["/tmp/fictional-shutdown-config"],
    )

    with pytest.raises(
        RuntimeError,
        match="fictional shutdown failure",
    ):
        postgres_workspace.shutdown_manager_provider()

    assert manager.close_attempts == 1
    assert postgres_workspace._manager_instance[0] is manager
    assert postgres_workspace._manager_config_path[0] is not None


def test_failed_shutdown_blocks_manager_reuse(monkeypatch):
    monkeypatch.setattr(
        postgres_workspace,
        "_manager_shutdown_failed",
        [True],
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        "/tmp/fictional-manager-config",
    )

    with pytest.raises(RuntimeError, match="shutdown failed"):
        postgres_workspace.manager_provider()

    with pytest.raises(RuntimeError, match="previously failed"):
        postgres_workspace.shutdown_manager_provider()


def test_failed_shutdown_state_is_not_silently_reset(monkeypatch):
    class FailingManager:
        def close(self):
            raise RuntimeError("fictional cleanup failure")

    manager = FailingManager()

    monkeypatch.setattr(
        postgres_workspace,
        "_manager_shutdown_failed",
        [False],
    )
    monkeypatch.setattr(
        postgres_workspace,
        "_manager_instance",
        [manager],
    )
    monkeypatch.setattr(
        postgres_workspace,
        "_manager_config_path",
        ["/tmp/fictional-config"],
    )

    with pytest.raises(RuntimeError, match="fictional cleanup failure"):
        postgres_workspace.shutdown_manager_provider()

    assert postgres_workspace._manager_shutdown_failed[0] is True

    with pytest.raises(RuntimeError, match="previously failed"):
        postgres_workspace.shutdown_manager_provider()

    assert postgres_workspace._manager_instance[0] is manager
    assert postgres_workspace._manager_shutdown_failed[0] is True
