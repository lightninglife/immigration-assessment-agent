"""Sprint 24A: live manager write-protection contracts.

Requires the disposable Sprint 23B PostgreSQL laboratory.
Fictional data only.
"""

import psycopg
import pytest

from test_sprint23b_live_manager import manager, TENANTS


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_manager_cannot_update_own_or_foreign_case(
    manager, suffix
):
    own_tenant = TENANTS[suffix]
    foreign_suffix = "b" if suffix == "a" else "a"
    foreign_tenant = TENANTS[foreign_suffix]

    for target_tenant in (own_tenant, foreign_tenant):
        with manager.tenant_transaction(own_tenant) as conn:
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege
            ):
                conn.execute(
                    """
                    UPDATE tenant_app.cases
                    SET applicant_id = %s
                    WHERE tenant_id = %s
                    """,
                    (
                        "fictional-unauthorized-update",
                        target_tenant,
                    ),
                )


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_manager_has_no_case_write_privileges(
    manager, suffix
):
    with manager.tenant_transaction(TENANTS[suffix]) as conn:
        permissions = conn.execute(
            """
            SELECT
                has_table_privilege(
                    current_user,
                    'tenant_app.cases',
                    'INSERT'
                ),
                has_table_privilege(
                    current_user,
                    'tenant_app.cases',
                    'UPDATE'
                ),
                has_table_privilege(
                    current_user,
                    'tenant_app.cases',
                    'DELETE'
                )
            """
        ).fetchone()

        assert permissions == (False, False, False)
