import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import create_user, require_identity, connect

client = TestClient(app)

@pytest.fixture(autouse=True)
def secure_db(tmp_path, monkeypatch):
    monkeypatch.setenv('IMMIGRATION_DB_PATH', str(tmp_path/'secure.sqlite3'))
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.pop(require_identity, None)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)

def auth(username, pw):
    r=client.post('/v1/auth/login', json={'username':username,'password':pw})
    assert r.status_code==200,r.text
    return {'Authorization':'Bearer '+r.json()['access_token']}

def case(headers):
    return client.post('/v1/workspace/cases', headers=headers, json={'profile':{'applicant_id':'fictional','consent_to_process':True}})

def setup():
    admin=create_user('admin','very-long-test-password','admin',bootstrap=True)
    r1=create_user('r1','very-long-test-password','reviewer')
    r2=create_user('r2','very-long-test-password','reviewer')
    viewer=create_user('viewer','very-long-test-password','viewer')
    return admin,r1,r2,viewer

def test_no_auth_rejected():
    assert client.get('/v1/workspace/cases').status_code==401
    assert client.post('/v1/workspace/cases',json={'profile':{'applicant_id':'x','consent_to_process':True}}).status_code==401

def test_bad_password_and_token():
    setup()
    assert client.post('/v1/auth/login',json={'username':'admin','password':'bad'}).status_code==401
    assert client.get('/v1/workspace/cases',headers={'Authorization':'Bearer bogus'}).status_code==401

def test_login_logout_revokes():
    setup(); a=auth('admin','very-long-test-password')
    assert client.get('/v1/auth/me',headers=a).status_code==200
    assert client.post('/v1/auth/logout',headers=a).status_code==200
    assert client.get('/v1/auth/me',headers=a).status_code==401

def test_reviewer_isolation_and_admin_access():
    setup(); a=auth('admin','very-long-test-password'); x=auth('r1','very-long-test-password'); y=auth('r2','very-long-test-password')
    cid=case(x).json()['id']
    assert client.get('/v1/workspace/cases/'+cid,headers=x).status_code==200
    assert client.get('/v1/workspace/cases/'+cid,headers=y).status_code==404
    assert client.get('/v1/workspace/cases/'+cid+'/documents',headers=y).status_code==404
    assert client.get('/v1/workspace/cases/'+cid+'/document-readiness',headers=y).status_code==404
    assert client.get('/v1/workspace/cases/'+cid+'/document-checklist',headers=y).status_code==404
    assert client.get('/v1/workspace/cases/'+cid+'/reports/latest.pdf',headers=y).status_code==404
    assert len(client.get('/v1/workspace/cases',headers=y).json()['items'])==0
    assert client.get('/v1/workspace/cases/'+cid,headers=a).status_code==200

def test_viewer_read_only():
    setup(); v=auth('viewer','very-long-test-password')
    assert case(v).status_code==403
    assert client.post('/v1/auth/users',headers=v,json={'username':'x','password':'very-long-test-password'}).status_code==403

def test_admin_create_and_assign():
    setup(); a=auth('admin','very-long-test-password'); x=auth('r1','very-long-test-password')
    uid=client.post('/v1/auth/users',headers=a,json={'username':'newuser','password':'very-long-test-password','role':'reviewer'}).json()['id']
    cid=case(x).json()['id']
    assert client.put('/v1/workspace/cases/'+cid+'/owner',headers=x,json={'owner_id':uid}).status_code==403
    assert client.put('/v1/workspace/cases/'+cid+'/owner',headers=a,json={'owner_id':uid}).status_code==200
    assert client.get('/v1/workspace/cases/'+cid,headers=x).status_code==404
    new=auth('newuser','very-long-test-password')
    assert client.get('/v1/workspace/cases/'+cid,headers=new).status_code==200

def test_bootstrap_only_once():
    setup()
    with pytest.raises(ValueError):
        create_user('evil','very-long-test-password','admin',bootstrap=True)

def test_no_plaintext_credentials_in_db():
    setup(); a=auth('admin','very-long-test-password')
    with connect() as conn:
        row=conn.execute('SELECT password_hash FROM users WHERE username=?',('admin',)).fetchone()
        assert row['password_hash'] != 'very-long-test-password'
        session=conn.execute('SELECT token_hash FROM sessions').fetchone()
        assert len(session['token_hash'])==64

def test_legacy_cases_admin_only():
    setup(); a=auth('admin','very-long-test-password'); x=auth('r1','very-long-test-password')
    cid=case(a).json()['id']
    with connect() as conn:
        conn.execute('UPDATE cases SET owner_id=NULL WHERE id=?',(cid,))
        conn.commit()
    assert client.get('/v1/workspace/cases/'+cid,headers=a).status_code==200
    assert client.get('/v1/workspace/cases/'+cid,headers=x).status_code==404
