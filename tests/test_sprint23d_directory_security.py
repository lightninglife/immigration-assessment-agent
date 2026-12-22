"""Sprint 23D: credential directory trust regression tests."""

import pytest

from app import postgres_workspace
from tests.test_sprint23c_credentials import write_credentials


@pytest.fixture(autouse=True)
def clean_manager():
    postgres_workspace.shutdown_manager_provider()
    yield
    postgres_workspace.shutdown_manager_provider()


def test_rejects_symlinked_parent_directory(monkeypatch, tmp_path):
    real_directory = tmp_path / "real"
    real_directory.mkdir()

    credentials = write_credentials(
        real_directory / "credentials.json"
    )

    linked_directory = tmp_path / "linked"
    linked_directory.symlink_to(
        real_directory,
        target_is_directory=True,
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(linked_directory / credentials.name),
    )

    with pytest.raises(RuntimeError, match="symlink|symbolic"):
        postgres_workspace.manager_provider()


def test_rejects_nested_parent_symlink(monkeypatch, tmp_path):
    real = tmp_path / "real"
    real.mkdir()

    nested = real / "nested"
    nested.mkdir()
    write_credentials(nested / "credentials.json")

    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(alias / "nested" / "credentials.json"),
    )

    with pytest.raises(RuntimeError, match="symlink|non-directory"):
        postgres_workspace.manager_provider()


def test_rejects_parent_directory_traversal(monkeypatch, tmp_path):
    directory = tmp_path / "private"
    directory.mkdir()

    credentials = write_credentials(
        directory / "credentials.json"
    )

    path_with_traversal = (
        directory / "unused" / ".." / credentials.name
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(path_with_traversal),
    )

    with pytest.raises(RuntimeError, match="noncanonical|traversal"):
        postgres_workspace.manager_provider()


def test_rejects_world_writable_parent(monkeypatch, tmp_path):
    directory = tmp_path / "unsafe"
    directory.mkdir()
    directory.chmod(0o777)

    credentials = write_credentials(
        directory / "credentials.json"
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(credentials),
    )

    with pytest.raises(RuntimeError, match="directory permissions"):
        postgres_workspace.manager_provider()


def test_accepts_private_parent_directory(monkeypatch, tmp_path):
    directory = tmp_path / "private"
    directory.mkdir()
    directory.chmod(0o700)

    credentials = write_credentials(
        directory / "credentials.json"
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(credentials),
    )

    manager = postgres_workspace.manager_provider()

    assert manager.capacity_snapshot()["pool_count"] == 0


def test_rejects_user_owned_sticky_world_writable_directory(
    monkeypatch, tmp_path
):
    directory = tmp_path / "unsafe_sticky"
    directory.mkdir()
    directory.chmod(0o1777)

    credentials = write_credentials(
        directory / "credentials.json"
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        str(credentials),
    )

    with pytest.raises(RuntimeError, match="directory permissions"):
        postgres_workspace.manager_provider()
