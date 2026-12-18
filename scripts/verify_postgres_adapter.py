"""Run against local Sprint 13 lab only. Creates fictional data, rolls it back."""
import os
from uuid import UUID
from app.postgres_adapter import PostgresRLSAdapter, create_local_lab_pool

A='11111111-1111-4111-8111-111111111111'
B='22222222-2222-4222-8222-222222222222'


def main():
    # Lab connects as postgres because Sprint 13's app_runtime is NOLOGIN.
    # This script is NOT a production authentication or database configuration.
    with create_local_lab_pool() as pool:
        adapter=PostgresRLSAdapter(pool, assume_lab_superuser=True)
        with pool.connection() as conn:
            with conn.transaction():
                conn.execute('INSERT INTO tenant_app.tenants(id,name) VALUES (%s,%s),(%s,%s) ON CONFLICT (id) DO NOTHING',
                             (A,'Fictional Firm A',B,'Fictional Firm B'))
                conn.execute('INSERT INTO tenant_app.cases(tenant_id,id,applicant_id) VALUES (%s,%s,%s),(%s,%s,%s) ON CONFLICT DO NOTHING',
                             (A,'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','fictional-a',B,'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb','fictional-b'))
        # Repeat with same physical connection (max_size=1).
        for tenant, expected in ((A,'fictional-a'),(B,'fictional-b'),(A,'fictional-a')):
            cases=adapter.list_cases(tenant)
            assert [row['applicant_id'] for row in cases] == [expected], (tenant,cases)
        # Without tenant setting, role must see no rows.
        with pool.connection() as conn:
            with conn.transaction():
                conn.execute('SET LOCAL ROLE app_runtime')
                assert conn.execute('SELECT count(*) FROM tenant_app.cases').fetchone()[0] == 0
        # Remove only this lab's fixed fictional test rows.
        with pool.connection() as conn:
            with conn.transaction():
                conn.execute('DELETE FROM tenant_app.cases WHERE id IN (%s,%s)',
                             ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'))
                conn.execute('DELETE FROM tenant_app.tenants WHERE id IN (%s,%s)',(A,B))
    print('PASS: Sprint 14A transaction-scoped tenant context and connection reuse')

if __name__ == '__main__':
    main()
