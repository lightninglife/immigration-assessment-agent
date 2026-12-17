"""Regression coverage for consolidated CEC assessment components."""
from datetime import date
from copy import deepcopy
from app.models import ApplicantProfile, LanguageTest
from app.cec import assess_cec
from app.rules.employment import evaluate_jobs
from app.rules.language import check_language
from app.rules.noc import verify_noc
from tests.test_cec import profile, TODAY


def job(**changes):
    data = profile().work_experience[0].model_dump(mode='json')
    data.update(changes)
    return data


def assessment(**changes):
    return assess_cec(profile(**changes), TODAY)


def test_two_consecutive_jobs_combine_to_qualify():
    a = job(start_date='2025-01-01', end_date='2025-08-01', hours_per_week=30)
    b = job(start_date='2025-08-01', end_date='2026-03-01', hours_per_week=30)
    r = assessment(work_experience=[a,b])
    assert r.result == 'potentially_eligible'
    assert r.audit['evidence']['employment']['hours_capped'] >= 1560


def test_overlapping_jobs_not_double_counted():
    a = job(start_date='2025-01-01', end_date='2025-07-01', hours_per_week=30)
    b = job(start_date='2025-01-01', end_date='2025-07-01', hours_per_week=30)
    r = assessment(work_experience=[a,b])
    assert r.result == 'not_eligible'
    assert r.audit['evidence']['employment']['hours_capped'] < 1000


def test_part_time_two_years_qualifies():
    r = assessment(work_experience=[job(start_date='2024-01-01', end_date='2026-01-01', hours_per_week=15)])
    assert r.result == 'potentially_eligible'


def test_invalid_noc_never_inferred_from_second_digit():
    assert verify_noc('19999').status == 'needs_review'
    r = assessment(work_experience=[job(noc_code='19999')])
    assert r.result == 'insufficient_information'


def test_unsupported_noc_with_valid_other_job_still_works():
    r = assessment(work_experience=[job(), job(noc_code='19999')])
    assert r.result == 'potentially_eligible'


def test_tef_legacy_score_required():
    t = dict(test_type='TEF_CANADA', test_date='2026-02-01', listening=300,
             reading=260, writing=340, speaking=340)
    assert assessment(language_tests=[t]).result == 'insufficient_information'
    assert assessment(language_tests=[dict(t, tef_score_scale='legacy_equivalence')]).result == 'potentially_eligible'


def test_tcf_nclc7():
    t = dict(test_type='TCF_CANADA', test_date='2026-02-01', listening=458,
             reading=453, writing=10, speaking=10)
    assert assessment(language_tests=[t]).result == 'potentially_eligible'


def test_pte_clb7_boundary():
    t = dict(test_type='PTE_CORE', test_date='2026-02-01', listening=60,
             reading=60, writing=69, speaking=68)
    assert assessment(language_tests=[t]).result == 'potentially_eligible'
    assert assessment(language_tests=[dict(t, writing=68)]).result == 'not_eligible'


def test_test_exact_two_year_anniversary_is_expired():
    t = LanguageTest(test_type='CELPIP_GENERAL', test_date=date(2024,12,17),
                     listening=10, reading=10, writing=10, speaking=10)
    assert check_language([t],7,TODAY)[0] == 'not_met'


def test_different_tests_cannot_mix_scores():
    a = dict(test_type='IELTS_GENERAL', test_date='2026-01-01', listening=8, reading=8, writing=0, speaking=0)
    b = dict(test_type='IELTS_GENERAL', test_date='2026-02-01', listening=0, reading=0, writing=8, speaking=8)
    assert assessment(language_tests=[a,b]).result == 'not_eligible'


def test_mixed_teer_uses_stricter_language():
    a = job(noc_code='22221', start_date='2025-01-01', end_date='2026-03-01')
    b = job(noc_code='21231', start_date='2025-01-01', end_date='2026-03-01')
    t = dict(test_type='IELTS_GENERAL', test_date='2026-01-01', listening=5, reading=4, writing=5, speaking=5)
    assert assessment(work_experience=[a,b],language_tests=[t]).result == 'not_eligible'


def test_audit_fingerprint_deterministic_and_no_identifier():
    r = assessment()
    assert len(r.audit['input_fingerprint_sha256']) == 64
    assert 'fictional-cec-001' not in str(r.audit)
    assert r.audit['persistence'] == 'response_only_not_stored'
    assert assessment().audit['input_fingerprint_sha256'] == r.audit['input_fingerprint_sha256']


def test_no_consent_does_not_generate_audit():
    r = assessment(consent_to_process=False)
    assert r.audit == {}


def test_missing_evidence_returns_insufficient():
    r = assessment(work_experience=[job(authorized=None)])
    assert r.result == 'insufficient_information'


def test_expired_work_outside_three_year_window():
    r = assessment(work_experience=[job(start_date='2020-01-01', end_date='2021-01-01')])
    assert r.result == 'not_eligible'
