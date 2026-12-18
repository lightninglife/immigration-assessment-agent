"""Cross-tenant denial regression tests using fictional cases only."""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import create_user, provision_tenant, require_identity

client = TestClient(app)
PW = 'long-fictional-password-123'

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('IMMIGRATION_DB_PATH', str(tmp_path/'tenants.sqlite3'))
    old = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(old)

def headers(username):
    response = client.post('/v1/auth/login', json={'username':username,'password':PW})
    assert response.status_code == 200, response.text
    return {'Authorization': 'Bearer ' + response.json()['access_token']}

def test_admins_and_case_sharing_cannot_cross_tenants():
    create_user('firm_a_admin',PW,'admin',bootstrap=True)
    tenant_b, user_b = provision_tenant('Fictional Firm B','firm_b_admin',PW)
    a = headers('firm_a_admin'); b = headers('firm_b_admin')
    case_a = client.post('/v1/workspace/cases',headers=a,json={'profile':{'applicant_id':'fake-a','consent_to_process':True}})
    assert case_a.status_code == 201, case_a.text
    cid = case_a.json()['id']
    assert client.get('/v1/workspace/cases/'+cid,headers=b).status_code == 404
    assert client.put('/v1/workspace/cases/'+cid+'/owner',headers=b,json={'owner_id':user_b}).status_code == 404
    assert client.post('/v1/workspace/cases/'+cid+'/grants',headers=b,json={'user_id':user_b}).status_code == 404
    assert client.post('/v1/workspace/cases/'+cid+'/grants',headers=a,json={'user_id':user_b}).status_code == 404
    assert client.put('/v1/workspace/cases/'+cid+'/owner',headers=a,json={'owner_id':user_b}).status_code == 404
    assert client.get('/v1/workspace/cases',headers=b).json()['items'] == []
    assert len(client.get('/v1/workspace/cases',headers=a).json()['items']) == 1
    assert client.get('/v1/auth/users',headers=b).json()['items'][0]['username'] == 'firm_b_admin'
    assert all(u['username'] != 'firm_b_admin' for u in client.get('/v1/auth/users',headers=a).json()['items'])
    assert client.get('/v1/auth/me',headers=b).json()['tenant_id'] == tenant_b

def test_tenant_admin_can_create_only_within_own_tenant():
    create_user('firm_a_admin',PW,'admin',bootstrap=True)
    tenant_b, _ = provision_tenant('Fictional Firm B','firm_b_admin',PW)
    b = headers('firm_b_admin')
    created = client.post('/v1/auth/users',headers=b,json={'username':'firm_b_reviewer','password':PW,'role':'reviewer'})
    assert created.status_code == 201, created.text
    assert client.get('/v1/auth/me',headers=headers('firm_b_reviewer')).json()['tenant_id'] == tenant_b
