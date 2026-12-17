from datetime import date
from fastapi.testclient import TestClient
from app.main import app
from app.models import ApplicantProfile, LanguageTest, WorkExperience
from app.intake import next_questions

client = TestClient(app)

def test_health():
    assert client.get('/health').json() == {'status':'ok'}

def test_consent_gate():
    r=client.post('/v1/intake/next',json={'applicant_id':'demo'})
    assert r.status_code==200
    assert r.json()['completion_state']=='consent_required'
    assert [q['id'] for q in r.json()['questions']]==['consent_to_process']

def test_initial_questions_after_consent():
    r=client.post('/v1/intake/next',json={'applicant_id':'demo','consent_to_process':True})
    ids={q['id'] for q in r.json()['questions']}
    assert {'age','marital_status','highest_education','language_tests','work_experience'} <= ids

def test_conditional_eca():
    p=ApplicantProfile(applicant_id='demo',consent_to_process=True,education_country='India')
    assert 'eca_completed' in {q.id for q in next_questions(p).questions}
    p.education_country='Canada'
    assert 'eca_completed' not in {q.id for q in next_questions(p).questions}

def test_complete_profile_ready_for_review():
    p=ApplicantProfile(applicant_id='demo', consent_to_process=True, age=29,country_of_citizenship='India',country_of_residence='Canada',marital_status='single',highest_education='bachelors',education_country='India',eca_completed=True,current_canadian_status='worker',current_permit_expiry=date(2027,5,1),dependants_count=0,immigration_history_status='none',canadian_work_experience_years=1,language_tests=[LanguageTest(test_type='IELTS_GENERAL',test_date=date(2026,5,1),listening=8,reading=7,writing=7,speaking=7)],work_experience=[WorkExperience(country='Canada',job_title='Software engineer',years=1,paid=True)])
    assert next_questions(p).completion_state=='ready_for_review'

def test_reject_invalid_age_and_unknown_fields():
    assert client.post('/v1/intake/next',json={'applicant_id':'demo','age':-1}).status_code==422
    assert client.post('/v1/intake/next',json={'applicant_id':'demo','secret':'unexpected'}).status_code==422
