"""Sprint 23D: concurrent provider lifecycle verification."""

import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import pytest

from app import postgres_workspace


def test_concurrent_initialization_reuses_one_manager(monkeypatch):
    class FakeManager:
        pass

    manager = FakeManager()
    calls = []
    barrier = threading.Barrier(8)

    monkeypatch.setattr(postgres_workspace, "_manager_instance", [None])
    monkeypatch.setattr(postgres_workspace, "_manager_config_path", [None])
    monkeypatch.setattr(postgres_workspace, "_manager_shutdown_failed", [False])
    @lru_cache(maxsize=1)
    def fake_configured_manager(path):
        calls.append(path)
        return manager

    monkeypatch.setattr(
        postgres_workspace,
        "_configured_manager",
        fake_configured_manager,
    )
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        "/tmp/fictional-manager-config.json",
    )

    def initialize(_):
        barrier.wait(timeout=5)
        return postgres_workspace.manager_provider()

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(initialize, range(8)))

    assert all(result is manager for result in results)
    assert len(calls) == 1
    assert len(set(calls)) == 1


def test_shutdown_waits_for_manager_initialization(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    shutdown_requested = threading.Event()

    class FakeManager:
        def __init__(self):
            self.close_calls = 0

        def close(self):
            self.close_calls += 1

    manager = FakeManager()

    monkeypatch.setattr(postgres_workspace, "_manager_instance", [None])
    monkeypatch.setattr(postgres_workspace, "_manager_config_path", [None])
    monkeypatch.setattr(postgres_workspace, "_manager_shutdown_failed", [False])

    @lru_cache(maxsize=1)
    def fake_configured_manager(path):
        started.set()
        assert release.wait(timeout=5)
        return manager

    monkeypatch.setattr(
        postgres_workspace,
        "_configured_manager",
        fake_configured_manager,
    )
    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE",
        "/tmp/fictional-manager-config.json",
    )

    def request_shutdown():
        shutdown_requested.set()
        postgres_workspace.shutdown_manager_provider()

    with ThreadPoolExecutor(max_workers=2) as executor:
        initialization = executor.submit(postgres_workspace.manager_provider)

        assert started.wait(timeout=5)

        shutdown = executor.submit(request_shutdown)

        try:
            assert shutdown_requested.wait(timeout=5)
            assert not shutdown.done()
        finally:
            release.set()

        assert initialization.result(timeout=5) is manager
        shutdown.result(timeout=5)

    assert manager.close_calls == 1
    assert postgres_workspace._manager_instance[0] is None
