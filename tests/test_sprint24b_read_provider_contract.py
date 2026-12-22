"""Sprint 24B: read-provider selection and fail-closed contracts."""

import pytest

from app import postgres_workspace as workspace


def test_reads_disabled_uses_legacy(monkeypatch):
    monkeypatch.delenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", raising=False)
    monkeypatch.setattr(workspace, "adapter", lambda: "legacy")
    monkeypatch.setattr(workspace, "manager_provider", lambda: "manager")

    assert workspace._case_document_read_provider() == "legacy"


def test_reads_enabled_uses_manager(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", "1")
    monkeypatch.setattr(workspace, "adapter", lambda: "legacy")
    monkeypatch.setattr(workspace, "manager_provider", lambda: "manager")

    assert workspace._case_document_read_provider() == "manager"


def test_list_flag_does_not_enable_read_manager(monkeypatch):
    monkeypatch.delenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", raising=False)
    monkeypatch.setenv("IMMIGRATION_PG_MANAGER_LIST_ENABLED", "1")
    monkeypatch.setattr(workspace, "adapter", lambda: "legacy")
    monkeypatch.setattr(workspace, "manager_provider", lambda: "manager")

    assert workspace._case_document_read_provider() == "legacy"


def test_read_flag_does_not_enable_list_manager(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", "1")
    monkeypatch.delenv("IMMIGRATION_PG_MANAGER_LIST_ENABLED", raising=False)
    monkeypatch.setattr(workspace, "adapter", lambda: "legacy")
    monkeypatch.setattr(workspace, "manager_provider", lambda: "manager")

    assert workspace._case_list_provider() == "legacy"


def test_manager_failure_never_falls_back(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_PG_MANAGER_READS_ENABLED", "1")

    def manager_failure():
        raise RuntimeError("Fictional manager unavailable")

    def forbidden_legacy():
        raise AssertionError("Legacy fallback must not happen")

    monkeypatch.setattr(workspace, "manager_provider", manager_failure)
    monkeypatch.setattr(workspace, "adapter", forbidden_legacy)

    with pytest.raises(RuntimeError, match="Fictional manager unavailable"):
        workspace._case_document_read_provider()
