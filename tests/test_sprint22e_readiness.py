import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import require_identity


app.dependency_overrides[require_identity] = lambda: {
    'id': 'test-admin',
    'username': 'test',
    'role': 'admin',
}

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv(
        'IMMIGRATION_DB_PATH',
        str(tmp_path / 'sprint22e.sqlite3'),
    )


def test_empty_document_registry_is_not_assessed():
    response = client.post(
        '/v1/workspace/cases',
        json={
            'profile': {
                'applicant_id': 'fictional-22e-001',
                'consent_to_process': True,
            }
        },
    )
    assert response.status_code == 201, response.text

    case_id = response.json()['id']
    result = client.get(
        f'/v1/workspace/cases/{case_id}/document-readiness'
    )

    assert result.status_code == 200, result.text
    data = result.json()
    assert data['case_id'] == case_id
    assert data['total_documents'] == 0
    assert data['verified_documents'] == 0
    assert data['outstanding_documents'] == 0
    assert data['readiness_status'] == 'not_assessed'
    assert all(value == 0 for value in data['status_counts'].values())
    assert 'do not establish immigration eligibility' in data['notice']


def test_mixed_document_statuses_require_action():
    response = client.post(
        '/v1/workspace/cases',
        json={
            'profile': {
                'applicant_id': 'fictional-22e-002',
                'consent_to_process': True,
            }
        },
    )
    assert response.status_code == 201, response.text

    case_id = response.json()['id']
    base = f'/v1/workspace/cases/{case_id}'

    for status in (
        'missing', 'requested', 'submitted', 'verified', 'rejected'
    ):
        result = client.post(
            base + '/documents',
            json={
                'document_type': 'fictional_test',
                'title': f'Fictional {status} document',
                'status': status,
            },
        )
        assert result.status_code == 201, result.text

    result = client.get(base + '/document-readiness')
    assert result.status_code == 200, result.text

    data = result.json()
    assert data['total_documents'] == 5
    assert data['verified_documents'] == 1
    assert data['outstanding_documents'] == 4
    assert data['readiness_status'] == 'action_required'
    assert data['status_counts'] == {
        'missing': 1,
        'requested': 1,
        'submitted': 1,
        'verified': 1,
        'rejected': 1,
    }


def test_all_registered_documents_verified():
    response = client.post(
        '/v1/workspace/cases',
        json={
            'profile': {
                'applicant_id': 'fictional-22e-003',
                'consent_to_process': True,
            }
        },
    )
    assert response.status_code == 201, response.text

    case_id = response.json()['id']
    base = f'/v1/workspace/cases/{case_id}'

    for document_type in ('passport', 'language_test'):
        result = client.post(
            base + '/documents',
            json={
                'document_type': document_type,
                'title': f'Fictional {document_type}',
                'status': 'verified',
            },
        )
        assert result.status_code == 201, result.text

    result = client.get(base + '/document-readiness')
    assert result.status_code == 200, result.text

    data = result.json()
    assert data['total_documents'] == 2
    assert data['verified_documents'] == 2
    assert data['outstanding_documents'] == 0
    assert data['readiness_status'] == 'all_registered_verified'
    assert 'do not establish immigration eligibility' in data['notice']
    assert 'professional approval' in data['notice']
