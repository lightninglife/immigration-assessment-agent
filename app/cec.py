"""CEC preliminary screening, conservative and versioned. Not a legal decision."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field
from .models import ApplicantProfile
from .rules.employment import evaluate_jobs
from .rules.language import check_language
from .rules.noc import NOC_VERSION
from .audit import build_audit

RULESET = 'CEC-screen-2026-12-17-v2'
SOURCES = [
    'https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/who-can-apply/canadian-experience-class.html',
    'https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/documents/language-test.html',
    'https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/find-national-occupation-code.html',
]

class Finding(BaseModel):
    criterion: str
    status: Literal['met', 'not_met', 'needs_review']
    explanation: str

class CECAssessment(BaseModel):
    applicant_id: str
    program: Literal['CEC'] = 'CEC'
    ruleset: str = RULESET
    as_of: date
    result: Literal['potentially_eligible', 'not_eligible', 'insufficient_information']
    findings: list[Finding]
    sources: list[str] = Field(default_factory=lambda: SOURCES.copy())
    audit: dict = Field(default_factory=dict)
    disclaimer: str = 'Preliminary decision support only. Not a legal opinion, IRCC determination, or guarantee of an invitation. Licensed professional review required.'


def assess_cec(profile: ApplicantProfile, as_of: date | None = None) -> CECAssessment:
    as_of = as_of or date.today()
    findings: list[Finding] = []
    evidence: dict = {'noc_registry': NOC_VERSION}
    def add(criterion, status, explanation):
        findings.append(Finding(criterion=criterion, status=status, explanation=explanation))

    if not profile.consent_to_process:
        add('consent', 'needs_review', 'Consent not recorded; no substantive screening performed.')
        return CECAssessment(applicant_id=profile.applicant_id, as_of=as_of,
                             result='insufficient_information', findings=findings)
    if profile.current_canadian_status in ('citizen', 'permanent_resident'):
        add('applicant_status', 'needs_review', 'Applicant reports citizenship or PR; confirm purpose of assessment.')
    if profile.intends_to_live_outside_quebec is True:
        add('residence_intent', 'met', 'Applicant declares intention to reside outside Quebec.')
    elif profile.intends_to_live_outside_quebec is False:
        add('residence_intent', 'not_met', 'Applicant declares intention to reside in Quebec.')
    else:
        add('residence_intent', 'needs_review', 'Residence intention not confirmed.')
    add('admissibility', 'needs_review', 'Admissibility always requires professional review.')

    teers = []
    if profile.work_experience_status == 'none':
        add('work', 'not_met', 'Applicant confirms no work experience.')
    elif not profile.work_experience:
        add('work', 'needs_review', 'Dated work records required.')
    else:
        work_status, teers, job_evidence, hours = evaluate_jobs(profile.work_experience, as_of)
        evidence['employment'] = {'hours_capped':hours, 'jobs':job_evidence,
                                  'method':'daily_pro_rata_30_hours_week_cap',
                                  'limitation':'Approximate calendar accounting; verify actual pay periods and authorized hours.'}
        add('work', work_status, f'{hours:.2f} capped hours credited in preceding three years; required 1,560 hours and 12 months. {len(teers)} verified TEER category/categories.')

    if profile.language_tests_status == 'none':
        add('language', 'not_met', 'Applicant confirms no approved language test.')
    elif not profile.language_tests:
        add('language', 'needs_review', 'Official language test results required.')
    elif not teers:
        add('language', 'needs_review', 'Qualifying occupation TEER not verified.')
    else:
        # Mixed-TEER experience: use the stricter threshold conservatively until
        # occupation-specific credited hours are independently verified.
        required_clb = 7 if any(t in (0, 1) for t in teers) else 5
        results = [check_language(profile.language_tests, required_clb, as_of)]
        evidence['language'] = [{'required_clb':required_clb, 'checks':results[0][2],
                                 'mixed_teer_policy':'stricter_threshold_when_mixed'}]
        if any(s == 'met' for s,_,_ in results):
            status = 'met'
        elif any(s == 'needs_review' for s,_,_ in results):
            status = 'needs_review'
        else:
            status = 'not_met'
        add('language', status, '; '.join(msg for _,msg,_ in results))

    decisive = {'residence_intent', 'work', 'language'}
    if any(f.criterion in decisive and f.status == 'not_met' for f in findings):
        result = 'not_eligible'
    elif all(any(f.criterion == c and f.status == 'met' for f in findings) for c in decisive):
        result = 'potentially_eligible'
    else:
        result = 'insufficient_information'
    audit = build_audit(profile, RULESET, as_of, findings, evidence)
    return CECAssessment(applicant_id=profile.applicant_id, as_of=as_of,
                         result=result, findings=findings, audit=audit)
