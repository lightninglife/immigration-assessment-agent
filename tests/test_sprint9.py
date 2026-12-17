import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import create_user, connect

client=TestClient(app)
PW='long-secure-test-password'
@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    monkeypatch.setenv('IMMIGRATION_DB_PATH',str(tmp_path/'s9.db'))
    saved=dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)

def token(name):
    r=client.post('/v1/auth/login',json={'username':name,'password':PW})
    assert r.status_code==200,r.text
    return {'Authorization':'Bearer '+r.json()['access_token']}

def setup():
    a=create_user('admin',PW,'admin',bootstrap=True)
    r=create_user('reviewer',PW,'reviewer')
    v=create_user('viewer',PW,'viewer')
    return a,r,v

def make_case(h):
    r=client.post('/v1/workspace/cases',headers=h,json={'profile':{'applicant_id':'fictional','consent_to_process':True}})
    assert r.status_code==201,r.text
    return r.json()['id']

def test_admin_lists_users_without_secrets():
    setup(); a=token('admin')
    r=client.get('/v1/auth/users',headers=a)
    assert r.status_code==200
    assert len(r.json()['items'])==3
    assert 'password_hash' not in str(r.json())

def test_viewer_requires_explicit_grant_and_revocation():
    _,_,viewer=setup(); a=token('admin'); r=token('reviewer'); v=token('viewer')
    cid=make_case(r)
    url=f'/v1/workspace/cases/{cid}'
    assert client.get(url,headers=v).status_code==404
    assert client.post(url+'/grants',headers=r,json={'user_id':viewer}).status_code==403
    assert client.post(url+'/grants',headers=a,json={'user_id':viewer}).status_code==201
    assert client.get(url,headers=v).status_code==200
    assert len(client.get('/v1/workspace/cases',headers=v).json()['items'])==1
    assert client.post(url+'/assessments',headers=v).status_code==403
    assert client.delete(url+'/grants/'+viewer,headers=a).status_code==200
    assert client.get(url,headers=v).status_code==404

def test_reviewer_grant_read_only_not_write():
    _,_,_=setup(); a=token('admin'); r=token('reviewer')
    other=create_user('other',PW,'reviewer'); o=token('other')
    cid=make_case(r); url=f'/v1/workspace/cases/{cid}'
    assert client.post(url+'/grants',headers=a,json={'user_id':other}).status_code==201
    assert client.get(url,headers=o).status_code==200
    assert client.post(url+'/assessments',headers=o).status_code==403
    assert client.post(url+'/documents',headers=o,json={'document_type':'language_test','title':'X'}).status_code==403

def test_disable_revokes_existing_token_and_blocks_login():
    _,reviewer,_=setup(); a=token('admin'); r=token('reviewer')
    response=client.patch(f'/v1/auth/users/{reviewer}/active',headers=a,json={'active':False})
    assert response.status_code==200
    assert client.get('/v1/auth/me',headers=r).status_code==401
    assert client.post('/v1/auth/login',json={'username':'reviewer','password':PW}).status_code==401
    assert client.patch(f'/v1/auth/users/{reviewer}/active',headers=a,json={'active':True}).status_code==200
    assert client.get('/v1/auth/me',headers=r).status_code==401
    assert token('reviewer')

def test_cannot_disable_self_or_last_admin():
    admin,_,_=setup(); a=token('admin')
    assert client.patch(f'/v1/auth/users/{admin}/active',headers=a,json={'active':False}).status_code==409

def test_security_events_admin_only():
    setup(); a=token('admin'); r=token('reviewer')
    assert client.get('/v1/auth/security-events',headers=r).status_code==403
    data=client.get('/v1/auth/security-events',headers=a).json()['items']
    assert any(x['event_type']=='login_succeeded' for x in data)
    assert 'access_token' not in str(data)

def test_unknown_user_grant_rejected():
    setup(); a=token('admin'); cid=make_case(a)
    assert client.post(f'/v1/workspace/cases/{cid}/grants',headers=a,json={'user_id':'unknown'}).status_code==404

def test_owner_reassignment_revokes_previous_owner_access():
    _,reviewer,_=setup(); a=token('admin'); r=token('reviewer')
    other=create_user('other',PW,'reviewer'); o=token('other')
    cid=make_case(r); url=f'/v1/workspace/cases/{cid}'
    assert client.put(url+'/owner',headers=a,json={'owner_id':other}).status_code==200
    assert client.get(url,headers=r).status_code==404
    assert client.get(url,headers=o).status_code==200

def test_security_events_do_not_expose_passwords():
    setup(); a=token('admin')
    client.post('/v1/auth/login',json={'username':'admin','password':'wrong-password-secret'})
    events=client.get('/v1/auth/security-events',headers=a).json()
    assert 'wrong-password-secret' not in str(events)
    assert any(e['event_type']=='login_failed' for e in events['items'])
