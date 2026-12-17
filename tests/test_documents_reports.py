import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import require_identity

app.dependency_overrides[require_identity] = lambda: {'id':'test-admin','username':'test','role':'admin'}
client=TestClient(app)
@pytest.fixture(autouse=True)
def isolate(tmp_path,monkeypatch):
    monkeypatch.setenv('IMMIGRATION_DB_PATH',str(tmp_path/'sprint7.sqlite3'))

def create():
    r=client.post('/v1/workspace/cases',json={'profile':{'applicant_id':'fictional-001','consent_to_process':True}})
    assert r.status_code==201,r.text
    return r.json()['id']

def test_document_create_and_list():
    c=create(); p=f'/v1/workspace/cases/{c}/documents'
    r=client.post(p,json={'document_type':'language_test','title':'IELTS report','status':'requested'})
    assert r.status_code==201 and r.json()['verified_at'] is None
    assert len(client.get(p).json()['items'])==1

def test_review_timestamp_and_audit():
    c=create(); p=f'/v1/workspace/cases/{c}/documents'
    d=client.post(p,json={'document_type':'passport','title':'Passport'}).json()
    r=client.put(p+'/'+d['id'],json={'document_type':'passport','title':'Passport','status':'verified','reviewer_notes':'fictional'})
    assert r.status_code==200 and r.json()['verified_at']
    events=client.get(f'/v1/workspace/cases/{c}/audit').json()['items']
    assert [e['event_type'] for e in events]==['case_created','document_registered','document_reviewed']
    assert 'fictional' not in str(events)

def test_rejected_clears_verification():
    c=create(); p=f'/v1/workspace/cases/{c}/documents'
    d=client.post(p,json={'document_type':'eca','title':'ECA','status':'verified'}).json()
    r=client.put(p+'/'+d['id'],json={'document_type':'eca','title':'ECA','status':'rejected'})
    assert r.json()['verified_at'] is None

def test_wrong_case_document_404():
    a,b=create(),create(); d=client.post(f'/v1/workspace/cases/{a}/documents',json={'document_type':'id','title':'ID'}).json()
    assert client.put(f'/v1/workspace/cases/{b}/documents/{d["id"]}',json={'document_type':'id','title':'ID'}).status_code==404

def test_invalid_status_422():
    c=create()
    assert client.post(f'/v1/workspace/cases/{c}/documents',json={'document_type':'id','title':'ID','status':'invented'}).status_code==422

def test_no_assessment_409():
    c=create()
    assert client.get(f'/v1/workspace/cases/{c}/reports/latest.pdf').status_code==409
    assert client.get(f'/v1/workspace/cases/{c}/document-checklist').status_code==409

def test_checklist_and_pdf():
    c=create(); base=f'/v1/workspace/cases/{c}'
    saved=client.post(base+'/assessments')
    assert saved.status_code==201
    assert saved.json()['assessment']['audit']['persistence']=='workspace_assessment_snapshot_stored'
    checklist=client.get(base+'/document-checklist')
    assert checklist.status_code==200 and len(checklist.json()['requirements'])>0
    pdf=client.get(base+'/reports/latest.pdf')
    assert pdf.status_code==200 and pdf.content.startswith(b'%PDF-')
    assert pdf.headers['content-type']=='application/pdf'
    assert pdf.headers['cache-control']=='no-store'

def test_pdf_does_not_modify_history():
    c=create(); base=f'/v1/workspace/cases/{c}'
    client.post(base+'/assessments')
    client.get(base+'/reports/latest.pdf')
    assert len(client.get(base+'/assessments').json()['items'])==1

def test_missing_case_404():
    assert client.get('/v1/workspace/cases/nonexistent/documents').status_code==404
    assert client.get('/v1/workspace/cases/nonexistent/reports/latest.pdf').status_code==404

def test_persistence_across_requests():
    c=create(); p=f'/v1/workspace/cases/{c}/documents'
    client.post(p,json={'document_type':'passport','title':'Passport'})
    assert client.get(p).json()['items'][0]['title']=='Passport'
