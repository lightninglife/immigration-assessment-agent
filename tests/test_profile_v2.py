from datetime import date
import pytest
from pydantic import ValidationError
from app.models import ApplicantProfile, EducationCredential, LanguageTest, WorkExperience
from app.intake import next_questions


def test_dependants_question_when_unknown():
    p = ApplicantProfile(applicant_id='demo', consent_to_process=True)
    assert 'dependants_count' in {q.id for q in next_questions(p).questions}


def test_permit_expiry_conditional():
    p = ApplicantProfile(applicant_id='demo', consent_to_process=True, current_canadian_status='worker')
    assert 'current_permit_expiry' in {q.id for q in next_questions(p).questions}
    p.current_canadian_status = 'outside_canada'
    assert 'current_permit_expiry' not in {q.id for q in next_questions(p).questions}


def test_explicit_no_records_suppresses_questions():
    p = ApplicantProfile(applicant_id='demo', consent_to_process=True, language_tests_status='none', work_experience_status='none', immigration_history_status='none')
    ids = {q.id for q in next_questions(p).questions}
    assert 'language_tests' not in ids
    assert 'work_experience' not in ids
    assert 'immigration_history_status' not in ids


def test_unknown_records_prompt_followup():
    p = ApplicantProfile(applicant_id='demo', consent_to_process=True)
    ids = {q.id for q in next_questions(p).questions}
    assert {'language_tests', 'work_experience', 'immigration_history_status'} <= ids


def test_inconsistent_collection_status_rejected():
    with pytest.raises(ValidationError):
        ApplicantProfile(applicant_id='demo', language_tests_status='provided')
    with pytest.raises(ValidationError):
        ApplicantProfile(applicant_id='demo', work_experience_status='none', work_experience=[WorkExperience(country='Canada', job_title='Engineer', years=1)])


def test_work_dates_and_hours_validation():
    with pytest.raises(ValidationError):
        WorkExperience(country='Canada', job_title='Engineer', years=1, start_date=date(2025, 1, 1), end_date=date(2024, 1, 1))
    with pytest.raises(ValidationError):
        WorkExperience(country='Canada', job_title='Engineer', years=1, hours_per_week=200)


def test_language_score_format_validation():
    with pytest.raises(ValidationError):
        LanguageTest(test_type='IELTS_GENERAL', test_date=date(2026, 1, 1), listening=10, reading=7, writing=7, speaking=7)


def test_education_record_parsing():
    p = ApplicantProfile(applicant_id='demo', education_credentials=[EducationCredential(level='bachelors', country='India', completed=True, completion_date=date(2021, 6, 1))])
    assert p.education_credentials[0].level == 'bachelors'


def test_nested_unknown_field_rejected():
    with pytest.raises(ValidationError):
        EducationCredential(level='bachelors', country='India', private_note='unexpected')
