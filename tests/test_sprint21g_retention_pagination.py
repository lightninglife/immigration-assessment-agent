"""Sprint 21G: retention preview pagination tests.

Fictional applicant records only.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_user, require_identity
from app.workspace import connection

client = TestClient(app)
PASSWORD = "fictional-test-password-123"


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IMMIGRATION_DB_PATH",
        str(tmp_path / "pagination.sqlite3"),
    )
    previous = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def login(username):
    response = client.post(
        "/v1/auth/login",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {
        "Authorization": "Bearer " + response.json()["access_token"]
    }


def create_old_case(headers, name, age_days):
    response = client.post(
        "/v1/workspace/cases",
        headers=headers,
        json={
            "profile": {
                "applicant_id": name,
                "consent_to_process": True,
            }
        },
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]

    timestamp = (
        datetime.now(timezone.utc) - timedelta(days=age_days)
    ).isoformat()

    with connection() as conn:
        conn.execute(
            "UPDATE cases SET updated_at=? WHERE id=?",
            (timestamp, case_id),
        )

    return case_id


def test_pagination_preserves_total_candidate_count():
    create_user("pagination_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("pagination_admin")

    oldest = create_old_case(admin, "fictional-oldest", 500)
    middle = create_old_case(admin, "fictional-middle", 450)
    newest = create_old_case(admin, "fictional-newest", 400)

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 2, "offset": 0},
    )

    assert response.status_code == 200, response.text
    report = response.json()

    assert report["candidate_count"] == 3
    assert report["limit"] == 2
    assert report["offset"] == 0
    assert [
        item["case_id"] for item in report["candidates"]
    ] == [oldest, middle]
    assert newest not in response.text


def test_second_page_and_offset_beyond_total():
    create_user("pagination_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("pagination_admin")

    oldest = create_old_case(admin, "fictional-oldest", 500)
    middle = create_old_case(admin, "fictional-middle", 450)
    newest = create_old_case(admin, "fictional-newest", 400)

    for offset, expected in (
        (0, [oldest, middle]),
        (2, [newest]),
        (10, []),
    ):
        response = client.get(
            "/v1/workspace/retention-preview",
            headers=admin,
            params={"days": 365, "limit": 2, "offset": offset},
        )
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["candidate_count"] == 3
        assert report["offset"] == offset
        assert [
            item["case_id"] for item in report["candidates"]
        ] == expected


def test_equal_timestamps_sort_by_case_id():
    create_user("pagination_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("pagination_admin")

    ids = [
        create_old_case(admin, f"fictional-tie-{i}", 400)
        for i in range(3)
    ]

    same_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=400)
    ).isoformat()

    with connection() as conn:
        for case_id in ids:
            conn.execute(
                "UPDATE cases SET updated_at=? WHERE id=?",
                (same_timestamp, case_id),
            )

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params={"days": 365, "limit": 2, "offset": 1},
    )

    assert response.status_code == 200, response.text
    assert [
        item["case_id"]
        for item in response.json()["candidates"]
    ] == sorted(ids)[1:3]


@pytest.mark.parametrize(
    "params",
    [
        {"days": 365, "limit": 0},
        {"days": 365, "limit": 101},
        {"days": 365, "limit": "abc"},
        {"days": 365, "offset": -1},
        {"days": 365, "offset": "abc"},
    ],
)
def test_invalid_pagination_parameters_are_rejected(params):
    create_user("pagination_admin", PASSWORD, "admin", bootstrap=True)
    admin = login("pagination_admin")

    response = client.get(
        "/v1/workspace/retention-preview",
        headers=admin,
        params=params,
    )
    assert response.status_code == 422


def test_paginated_results_remain_tenant_isolated():
    from app.security import provision_tenant

    create_user("firm_a_admin", PASSWORD, "admin", bootstrap=True)
    provision_tenant("Fictional Firm B", "firm_b_admin", PASSWORD)

    admin_a = login("firm_a_admin")
    admin_b = login("firm_b_admin")

    a_oldest = create_old_case(admin_a, "fictional-a-oldest", 500)
    a_newest = create_old_case(admin_a, "fictional-a-newest", 400)

    b_oldest = create_old_case(admin_b, "fictional-b-oldest", 600)
    b_newest = create_old_case(admin_b, "fictional-b-newest", 450)

    for headers, expected, excluded in (
        (admin_a, [a_oldest, a_newest], [b_oldest, b_newest]),
        (admin_b, [b_oldest, b_newest], [a_oldest, a_newest]),
    ):
        for offset, expected_case in enumerate(expected):
            response = client.get(
                "/v1/workspace/retention-preview",
                headers=headers,
                params={
                    "days": 365,
                    "limit": 1,
                    "offset": offset,
                },
            )

            assert response.status_code == 200, response.text
            report = response.json()

            assert report["candidate_count"] == 2
            assert report["limit"] == 1
            assert report["offset"] == offset
            assert [
                item["case_id"]
                for item in report["candidates"]
            ] == [expected_case]

            for other_case in excluded:
                assert other_case not in response.text
