"""Sprint 24C: populated manager-backed assessment reads.

Disposable PostgreSQL lab only. All records are fictional.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from app import postgres_workspace as workspace
from app.models import ApplicantProfile
from app.fsw import FSWDetails
from test_sprint23b_live_manager import TENANTS, manager


CASES = {
    "a": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "b": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
}


def privileged_sql(sql):
    result = subprocess.run(
        [
            "docker", "exec", "-i",
            "immigration-sprint23b-postgres",
            "psql", "-X", "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", "immigration_lab",
        ],
        input=sql,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout


@pytest.mark.parametrize("suffix", ["a", "b"])
def test_populated_assessments_via_live_manager(
    manager, monkeypatch, suffix
):
    if os.environ.get("IMMIGRATION_PG_23B_LIVE_TESTS") != "1":
        pytest.skip("Disposable PostgreSQL lab disabled")

    tenant = TENANTS[suffix]
    case_id = CASES[suffix]

    with manager.tenant_transaction(tenant) as conn:
        case = workspace._visible_case_for_read(
            conn,
            case_id,
            {
                "id": f"fictional-admin-{suffix}",
                "role": "admin",
                "tenant_id": tenant,
            },
        )

    profile = ApplicantProfile.model_validate(case[4])
    fsw = FSWDetails.model_validate(case[5])

    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "profile": profile.model_dump(mode="json"),
                "fsw": fsw.model_dump(mode="json"),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()

    marker = f"sprint24c-{uuid4().hex}"

    records = [
        (
            str(uuid4()),
            {
                "created_at": "2026-12-22T10:00:00Z",
                "input_sha256": fingerprint,
                "test_marker": marker,
                "test_kind": "current",
            },
        ),
        (
            str(uuid4()),
            {
                "created_at": "2026-12-22T09:00:00Z",
                "input_sha256": "0" * 64,
                "test_marker": marker,
                "test_kind": "stale",
            },
        ),
        (
            str(uuid4()),
            {
                "created_at": "2026-12-22T08:00:00Z",
                "test_marker": marker,
                "test_kind": "unknown",
            },
        ),
    ]

    ids = [record_id for record_id, _ in records]

    values = ",\n".join(
        "("
        + f"'{tenant}'::uuid, "
        + f"'{record_id}'::uuid, "
        + f"'{case_id}'::uuid, "
        + "'" + json.dumps(snapshot).replace("'", "''") + "'::jsonb"
        + ")"
        for record_id, snapshot in records
    )

    insert_sql = (
        "INSERT INTO tenant_app.assessments "
        "(tenant_id, id, case_id, result_json) VALUES\n"
        + values + ";\n"
    )

    id_list = ", ".join(f"'{record_id}'::uuid" for record_id in ids)

    cleanup_sql = (
        "DELETE FROM tenant_app.assessments "
        f"WHERE id IN ({id_list}) "
        f"AND tenant_id = '{tenant}'::uuid;\n"
    )

    monkeypatch.setenv(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED", "1"
    )
    monkeypatch.setattr(
        workspace, "manager_provider", lambda: manager
    )

    def forbidden_adapter():
        raise AssertionError("Legacy adapter was invoked")

    monkeypatch.setattr(
        workspace, "adapter", forbidden_adapter
    )

    try:
        privileged_sql(insert_sql)

        response = workspace.list_postgres_assessments(
            case_id,
            identity={
                "id": f"fictional-admin-{suffix}",
                "role": "admin",
                "tenant_id": tenant,
            },
        )

        items = [
            item for item in response["items"]
            if item.get("test_marker") == marker
        ]

        assert len(items) == 3
        assert [item["test_kind"] for item in items] == [
            "current", "stale", "unknown"
        ]
        assert [item["freshness"] for item in items] == [
            "current", "stale", "unknown"
        ]

        assert all(item["case_id"] == case_id for item in items)
        assert all(
            item["current_case_version"] == case[1]
            for item in items
        )
        assert {item["id"] for item in items} == set(ids)

        other = TENANTS["b" if suffix == "a" else "a"]
        with manager.tenant_transaction(other) as conn:
            visible = conn.execute(
                "SELECT id FROM tenant_app.assessments "
                "WHERE case_id = %s",
                (case_id,),
            ).fetchall()

        assert visible == []

    finally:
        privileged_sql(cleanup_sql)
