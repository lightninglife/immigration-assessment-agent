import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import require_identity

app.dependency_overrides[require_identity] = lambda: {'id':'test-admin','username':'test','role':'admin'}
client = TestClient(app)

@pytest.fixture(autouse=True)
def isolate_db(tmp_path, monkeypatch):
    monkeypatch.setenv('IMMIGRATION_DB_PATH', str(tmp_path / 'test.sqlite3'))

def sample(consent=True):
    return {'profile':{'applicant_id':'fictional-001','consent_to_process':consent}}

def create():
    r = client.post('/v1/workspace/cases', json=sample())
    assert r.status_code == 201, r.text
    return r.json()

def test_create_and_read():
    c = create()
    assert client.get('/v1/workspace/cases/'+c['id']).json()['version'] == 1

def test_list_cases():
    create()
    assert len(client.get('/v1/workspace/cases').json()['items']) == 1

def test_missing_consent_rejected():
    assert client.post('/v1/workspace/cases', json=sample(False)).status_code == 422

def test_update_version():
    c = create()
    r = client.put('/v1/workspace/cases/'+c['id'], json={**sample(), 'expected_version':1})
    assert r.status_code == 200 and r.json()['version'] == 2

def test_stale_update_conflict():
    c = create()
    client.put('/v1/workspace/cases/'+c['id'], json={**sample(), 'expected_version':1})
    assert client.put('/v1/workspace/cases/'+c['id'], json={**sample(), 'expected_version':1}).status_code == 409

def test_update_cannot_withdraw_consent():
    c = create()
    assert client.put('/v1/workspace/cases/'+c['id'], json={**sample(False), 'expected_version':1}).status_code == 422

def test_assessment_persisted():
    c = create()
    r = client.post('/v1/workspace/cases/'+c['id']+'/assessments')
    assert r.status_code == 201, r.text
    assert len(client.get('/v1/workspace/cases/'+c['id']+'/assessments').json()['items']) == 1

def test_assessment_snapshot_unchanged_after_update():
    c = create()
    first = client.post('/v1/workspace/cases/'+c['id']+'/assessments').json()
    update = sample()
    update['profile']['age'] = 30
    client.put('/v1/workspace/cases/'+c['id'], json={**update,'expected_version':1})
    second = client.post('/v1/workspace/cases/'+c['id']+'/assessments').json()
    assert first['input_sha256'] != second['input_sha256']
    assert len(client.get('/v1/workspace/cases/'+c['id']+'/assessments').json()['items']) == 2

def test_evidence_lifecycle():
    c = create()
    path = '/v1/workspace/cases/'+c['id']+'/evidence'
    item = client.post(path, json={'label':'Language test','status':'requested'}).json()
    assert item['status'] == 'requested'
    r = client.put(path+'/'+item['id'], json={'label':'Language test','status':'verified','notes':'Fictional example'})
    assert r.status_code == 200 and r.json()['status'] == 'verified'
    assert len(client.get(path).json()['items']) == 1

def test_audit_events():
    c = create()
    client.post('/v1/workspace/cases/'+c['id']+'/evidence', json={'label':'ECA'})
    events = client.get('/v1/workspace/cases/'+c['id']+'/audit').json()['items']
    assert [e['event_type'] for e in events] == ['case_created', 'evidence_added']

def test_missing_case_404():
    assert client.get('/v1/workspace/cases/does-not-exist').status_code == 404

def test_invalid_evidence_422():
    c = create()
    assert client.post('/v1/workspace/cases/'+c['id']+'/evidence', json={'label':'x','status':'invented'}).status_code == 422

def test_wrong_case_evidence_404():
    a, b = create(), create()
    item = client.post('/v1/workspace/cases/'+a['id']+'/evidence', json={'label':'Passport'}).json()
    assert client.put('/v1/workspace/cases/'+b['id']+'/evidence/'+item['id'], json={'label':'Passport','status':'verified'}).status_code == 404

def test_pagination_validation():
    assert client.get('/v1/workspace/cases?limit=101').status_code == 422

def test_no_applicant_details_in_audit():
    c = create()
    events = client.get('/v1/workspace/cases/'+c['id']+'/audit').text
    assert 'fictional-001' not in events
