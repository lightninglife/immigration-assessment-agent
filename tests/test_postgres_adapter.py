
"""Sprint 14A/14B PostgreSQL adapter tests."""

from contextlib import contextmanager
from uuid import UUID

import pytest

from app.postgres_adapter import (
    PostgresRLSAdapter,
    validated_tenant_id,
)

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


class FakeConnection:
    def __init__(self):
        self.tenant = None
        self.role = None
        self.calls = []

    @contextmanager
    def transaction(self):
        try:
            yield self
        finally:
            self.tenant = None
            self.role = None

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

        if sql == "SET LOCAL ROLE app_runtime":
            self.role = "app_runtime"

        elif sql.startswith("SELECT set_config"):
            self.tenant = params[0]

        elif sql.startswith("SELECT id, applicant_id"):
            assert self.role == "app_runtime"

        return self

    def fetchall(self):
        records = {
            A: [
                (
                    "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "fictional-a",
                )
            ],
            B: [
                (
                    "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
                    "fictional-b",
                )
            ],
        }

        return records.get(self.tenant, [])


class FakePool:
    def __init__(self):
        self.conn = FakeConnection()

    @contextmanager
    def connection(self):
        yield self.conn


def test_rejects_missing_or_invalid_tenant():
    for invalid in (None, "", "not-a-uuid", "a" * 200):
        with pytest.raises(ValueError):
            validated_tenant_id(invalid)


def test_tenant_context_is_parameterized_and_local():
    pool = FakePool()
    adapter = PostgresRLSAdapter(
        pool,
        assume_lab_superuser=True,
    )

    assert adapter.list_cases(A)[0]["applicant_id"] == "fictional-a"
    assert pool.conn.tenant is None

    assert adapter.list_cases(B)[0]["applicant_id"] == "fictional-b"
    assert pool.conn.tenant is None

    assert pool.conn.calls[1] == (
        "SELECT set_config('app.tenant_id', %s, true)",
        (A,),
    )


def test_failed_transaction_clears_tenant_context():
    pool = FakePool()
    adapter = PostgresRLSAdapter(
        pool,
        assume_lab_superuser=True,
    )

    with pytest.raises(RuntimeError):
        with adapter.tenant_transaction(A):
            raise RuntimeError("simulate request failure")

    assert pool.conn.tenant is None
    assert adapter.list_cases(B)[0]["applicant_id"] == "fictional-b"


def test_no_implicit_superuser_role_switch():
    pool = FakePool()
    adapter = PostgresRLSAdapter(pool)

    with adapter.tenant_transaction(A):
        assert pool.conn.role is None

    assert not any(
        sql.startswith("SET LOCAL ROLE")
        for sql, _ in pool.conn.calls
    )


def test_legacy_tenant_maps_to_stable_uuid():
    """Legacy SQLite tenant must have a stable PostgreSQL identity."""

    first = validated_tenant_id("legacy-default")
    second = validated_tenant_id("legacy-default")

    # The mapping must be deterministic.
    assert first == second

    # The resulting value must be a valid canonical UUID.
    assert str(UUID(first)) == first

    # Existing UUID tenant IDs must remain unchanged.
    assert validated_tenant_id(A) == A
    assert validated_tenant_id(B) == B

    # Legacy tenant must not overlap known fictional tenants.
    assert first not in (A, B)

    # Unknown legacy-style identifiers must remain invalid.
    with pytest.raises(ValueError):
        validated_tenant_id("unknown-tenant")
