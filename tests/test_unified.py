from datetime import date
from fastapi.testclient import TestClient
from app.main import app
from app.models import ApplicantProfile
from app.unified import UnifiedRequest, assess_all

client = TestClient(app)

def profile(**kwargs):
    return ApplicantProfile(applicant_id='fictional-001', consent_to_process=True, **kwargs)

def test_both_programs_and_ruleset():
    result = assess_all(UnifiedRequest(profile=profile(), as_of=date(2026, 12, 17)))
    assert set(result.programs) == {'cec', 'fsw'}
    assert result.programs['cec'].ruleset.startswith('CEC-')
    assert result.programs['fsw'].ruleset.startswith('FSW-')
    assert result.as_of == result.programs['cec'].as_of == result.programs['fsw'].as_of

def test_missing_evidence_is_not_eligibility():
    result = assess_all(UnifiedRequest(profile=profile(), as_of=date(2026, 12, 17)))
    assert result.overall_status == 'review_required'
    assert any(x.criterion == 'work' and x.program == 'CEC' for x in result.evidence_checklist)
    assert any(x.criterion.startswith('points_') for x in result.evidence_checklist)

def test_explicit_quebec_intent_blocks_both():
    result = assess_all(UnifiedRequest(profile=profile(intends_to_live_outside_quebec=False)))
    assert result.programs['cec'].result == 'not_eligible'
    assert result.programs['fsw'].result == 'not_eligible'
    assert result.overall_status == 'no_pathway_identified'

def test_no_consent_no_fsw_point_requests():
    p = ApplicantProfile(applicant_id='fictional-002', consent_to_process=False)
    result = assess_all(UnifiedRequest(profile=p))
    assert result.overall_status == 'review_required'
    assert not any(x.criterion.startswith('points_') for x in result.evidence_checklist)
    assert result.programs['cec'].result == 'insufficient_information'
    assert result.programs['fsw'].result == 'insufficient_information'

def test_http_endpoint_schema():
    response = client.post('/v1/assessment/all', json={'profile': profile().model_dump(mode='json'), 'as_of': '2026-12-17'})
    assert response.status_code == 200
    data = response.json()
    assert set(data['programs']) == {'cec', 'fsw'}
    assert data['as_of'] == '2026-12-17'
    assert data['audit']['persistence'] == 'response_only_not_stored'

def test_invalid_fsw_details_rejected():
    response = client.post('/v1/assessment/all', json={'profile': profile().model_dump(mode='json'), 'fsw': {'adaptability_points_reviewed': 20}})
    assert response.status_code == 422
