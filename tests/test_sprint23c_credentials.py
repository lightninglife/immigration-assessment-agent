"""Sprint 23C: credential-file security regression tests."""

import json

import pytest

from app import postgres_workspace


TENANT = "11111111-1111-4111-8111-111111111111"


def write_credentials(path):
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


@pytest.fixture(autouse=True)
def clean_manager():
    postgres_workspace.shutdown_manager_provider()
    yield
    postgres_workspace.shutdown_manager_provider()


def test_rejects_symlink_credential_file(monkeypatch, tmp_path):
    target = write_credentials(tmp_path / "target.json")
    link = tmp_path / "credentials.json"
    link.symlink_to(target)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(link),
    )

    with pytest.raises(RuntimeError, match="symlink|symbolic"):
        postgres_workspace.manager_provider()


def test_rejects_world_readable_credentials(monkeypatch, tmp_path):
    path = write_credentials(tmp_path / "credentials.json")
    path.chmod(0o644)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path),
    )

    with pytest.raises(RuntimeError, match="permissions"):
        postgres_workspace.manager_provider()


def test_accepts_private_regular_file(monkeypatch, tmp_path):
    path = write_credentials(tmp_path / "credentials.json")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path),
    )

    manager = postgres_workspace.manager_provider()

    assert manager.credential_generation(TENANT) == 0
    assert manager.capacity_snapshot()["pool_count"] == 0


def test_replacing_credentials_does_not_reload_manager(
    monkeypatch, tmp_path
):
    path = write_credentials(tmp_path / "credentials.json")

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path),
    )

    original = postgres_workspace.manager_provider()

    replacement = tmp_path / "replacement.json"
    write_credentials(replacement)

    replacement.replace(path)

    reused = postgres_workspace.manager_provider()

    assert reused is original
    assert reused.credential_generation(TENANT) == 0
