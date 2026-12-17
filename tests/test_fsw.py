from datetime import date
from fastapi.testclient import TestClient
from app.main import app
from app.fsw import FSWRequest, FSWDetails, assess_fsw
from app.models import ApplicantProfile, LanguageTest, WorkExperience

ASOF = date(2026,12,17)
def profile(**overrides):
    data = dict(applicant_id='fictional', consent_to_process=True, age=29, intends_to_live_outside_quebec=True)
    data.update(overrides)
    return ApplicantProfile(**data)
def run(p, **details):
    return assess_fsw(FSWRequest(profile=p,fsw=FSWDetails(**details)), ASOF)
def test_empty_profile_needs_info():
    a=run(profile())
    assert a.result == 'insufficient_information' and a.maximum_possible_points == 100

def test_no_consent_blocks():
    a=run(profile(consent_to_process=False))
    assert a.result == 'insufficient_information' and a.factors == []

def test_quebec_is_negative():
    assert run(profile(intends_to_live_outside_quebec=False)).result == 'not_eligible'

def test_no_language_negative():
    assert run(profile(language_tests_status='none')).result == 'not_eligible'

def test_no_work_negative():
    assert run(profile(work_experience_status='none')).result == 'not_eligible'

def test_age_table():
    for age,expected in [(18,12),(35,12),(36,11),(40,7),(46,1),(47,0),(17,0)]:
        a=run(profile(age=age))
        assert next(f.awarded for f in a.factors if f.factor=='age') == expected

def test_age_from_dob():
    a=run(profile(age=50,date_of_birth=date(1990,12,18)))
    assert next(f.awarded for f in a.factors if f.factor=='age') == 12

def test_work_points():
    for years,pts in [(0,0),(1,9),(2,11),(3,11),(4,13),(5,13),(6,15)]:
        a=run(profile(),skilled_years_verified=years)
        assert next(f.awarded for f in a.factors if f.factor=='skilled_work')==pts

def test_reviewed_language_points():
    a=run(profile(),verified_first_language_clb=dict(listening=9,reading=8,writing=7,speaking=9),first_language_clb_evidence_reviewed=True,verified_second_language_clb5=True,second_language_evidence_reviewed=True)
    assert next(f.awarded for f in a.factors if f.factor=='official_languages')==25

def test_unreviewed_language_not_awarded():
    a=run(profile(),verified_first_language_clb=dict(listening=9,reading=9,writing=9,speaking=9))
    assert next(f.awarded for f in a.factors if f.factor=='official_languages') is None

def test_unknown_noc_not_verified():
    a=run(profile(),primary_noc='99999',continuous_primary_noc_year_verified=True)
    assert next(f.status for f in a.minimum_requirements if f.criterion=='primary_occupation_work')=='needs_review'

def test_offer_unreviewed_not_awarded():
    a=run(profile())
    assert next(f.awarded for f in a.factors if f.factor=='arranged_employment') is None

def test_funds_negative():
    a=run(profile(),proof_of_funds_exempt_reviewed=False,proof_of_funds_sufficient_reviewed=False)
    assert a.result == 'not_eligible'

def test_api_endpoint():
    resp=TestClient(app).post('/v1/assessment/fsw',json={'profile':profile().model_dump(mode='json')})
    assert resp.status_code==200 and resp.json()['program']=='FSW'

def test_all_points_known_but_education_missing():
    a=run(profile(),skilled_years_verified=6,valid_arranged_employment_reviewed=True,adaptability_points_reviewed=10,verified_first_language_clb=dict(listening=9,reading=9,writing=9,speaking=9),first_language_clb_evidence_reviewed=True,verified_second_language_clb5=True,second_language_evidence_reviewed=True)
    assert a.result=='insufficient_information'
