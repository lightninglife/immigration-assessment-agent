"""Sprint 24B: anonymous callers must not access case/document reads."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import require_identity


CASE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

URLS = [
    f"/v1/postgres-pilot/cases/{CASE_ID}",
    f"/v1/postgres-pilot/cases/{CASE_ID}/documents",
    f"/v1/postgres-pilot/cases/{CASE_ID}/document-readiness",
]


@pytest.mark.parametrize("url", URLS)
def test_anonymous_case_document_read_rejected(url):
    original = dict(app.dependency_overrides)

    try:
        app.dependency_overrides.pop(require_identity, None)

        with TestClient(app) as client:
            response = client.get(url)

        assert response.status_code in (401, 403)
        assert CASE_ID not in response.text

    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
