from datetime import date, timedelta
from fastapi.testclient import TestClient
from app.main import app
from app.models import ApplicantProfile
from app.cec import assess_cec

TODAY = date(2026, 12, 17)

def profile(**changes):
    base = dict(applicant_id='fictional-cec-001', consent_to_process=True,
                intends_to_live_outside_quebec=True,
                language_tests_status='provided',
                language_tests=[dict(test_type='IELTS_GENERAL', test_date='2026-01-01',
                                     listening=7, reading=7, writing=7, speaking=7)],
                work_experience_status='provided',
                work_experience=[dict(country='Canada', noc_code='21231', job_title='Software engineer',
                                      years=2, paid=True, authorized=True, physically_in_canada=True,
                                      canadian_employer=True, self_employed=False, full_time_student=False,
                                      noc_duties_match=True, hours_per_week=40,
                                      start_date='2025-01-01', end_date='2026-06-01')])
    base.update(changes)
    return ApplicantProfile.model_validate(base)

def result(**changes):
    return assess_cec(profile(**changes), TODAY)

def test_qualified_is_only_potential():
    assert result().result == 'potentially_eligible'

def test_consent_gate():
    r = result(consent_to_process=False)
    assert r.result == 'insufficient_information' and len(r.findings) == 1

def test_quebec_intent():
    assert result(intends_to_live_outside_quebec=False).result == 'not_eligible'

def test_no_language_test():
    assert result(language_tests=[], language_tests_status='none').result == 'not_eligible'

def test_low_language():
    t = [dict(test_type='IELTS_GENERAL', test_date='2026-01-01', listening=5, reading=5, writing=5, speaking=5)]
    assert result(language_tests=t).result == 'not_eligible'

def test_no_work():
    assert result(work_experience=[], work_experience_status='none').result == 'not_eligible'

def test_missing_work_evidence():
    w = profile().work_experience[0].model_dump(mode='json')
    w['authorized'] = None
    assert result(work_experience=[w]).result == 'insufficient_information'

def test_student_work_not_approved():
    w = profile().work_experience[0].model_dump(mode='json')
    w['full_time_student'] = True
    assert result(work_experience=[w]).result == 'insufficient_information'

def test_expired_language():
    t = [dict(test_type='IELTS_GENERAL', test_date='2023-01-01', listening=8, reading=8, writing=8, speaking=8)]
    assert result(language_tests=t).result == 'not_eligible'

def test_teer2_ielts_clb5():
    w = profile().work_experience[0].model_dump(mode='json')
    w['noc_code'] = '22221'
    t = [dict(test_type='IELTS_GENERAL', test_date='2026-01-01', listening=5, reading=4, writing=5, speaking=5)]
    assert result(work_experience=[w], language_tests=t).result == 'potentially_eligible'

def test_api_endpoint():
    client = TestClient(app)
    r = client.post('/v1/assessment/cec', json=profile().model_dump(mode='json'))
    assert r.status_code == 200 and r.json()['program'] == 'CEC'

def test_existing_intake_endpoint():
    client = TestClient(app)
    r = client.post('/v1/intake/next', json=profile().model_dump(mode='json'))
    assert r.status_code == 200
