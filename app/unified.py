"""Cross-program orchestration; no new eligibility rules or automatic legal recommendations."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field
from .models import ApplicantProfile
from .cec import CECAssessment, assess_cec
from .fsw import FSWDetails, FSWAssessment, assess_fsw, FSWRequest

RULESET = 'UNIFIED-screen-2026-12-17-v1'

class UnifiedRequest(BaseModel):
    profile: ApplicantProfile
    fsw: FSWDetails = Field(default_factory=FSWDetails)
    as_of: date | None = None

class EvidenceItem(BaseModel):
    program: Literal['CEC', 'FSW']
    criterion: str
    status: Literal['met', 'not_met', 'needs_review']
    action: str

class UnifiedAssessment(BaseModel):
    applicant_id: str
    ruleset: str = RULESET
    as_of: date
    overall_status: Literal['potential_pathway_identified', 'review_required', 'no_pathway_identified']
    programs: dict[str, CECAssessment | FSWAssessment]
    evidence_checklist: list[EvidenceItem]
    comparison: str
    audit: dict
    disclaimer: str = 'Preliminary decision support for licensed professional review; not legal advice, CRS scoring, or an IRCC determination.'

_ACTIONS = {
    'consent': 'Obtain informed permission before processing applicant data.',
    'residence_intent': 'Confirm intention to live outside Quebec.',
    'admissibility': 'Refer admissibility questions to a licensed immigration professional.',
    'work': 'Verify dated Canadian employment, pay records, work authorization, duties and capped hours.',
    'language': 'Verify official test report, conversion, four abilities and test validity.',
    'primary_occupation_work': 'Verify one continuous qualifying year in the primary NOC and supporting duties.',
    'education': 'Verify completed credentials and, where required, valid ECA.',
    'settlement_funds': 'Verify applicable funds requirement or exemption and supporting records.',
    'first_language_points': 'Verify first-language CLB/NCLC in each of four abilities.',
}

def assess_all(request: UnifiedRequest) -> UnifiedAssessment:
    p = request.profile
    as_of = request.as_of or date.today()
    # No substantive eligibility assessment without consent. Both engines enforce this.
    cec = assess_cec(p, as_of=as_of)
    fsw = assess_fsw(FSWRequest(profile=p, fsw=request.fsw), as_of=as_of)
    checklist = []
    for program, findings in [('CEC', cec.findings), ('FSW', fsw.minimum_requirements)]:
        for finding in findings:
            if finding.status != 'met':
                checklist.append(EvidenceItem(program=program, criterion=finding.criterion,
                                              status=finding.status,
                                              action=_ACTIONS.get(finding.criterion, 'Review this requirement and supporting documents.')))
    if p.consent_to_process:
        for factor in fsw.factors:
            if factor.awarded is None:
                checklist.append(EvidenceItem(program='FSW', criterion='points_' + factor.factor,
                                              status='needs_review', action='Verify evidence for FSW selection factor: ' + factor.factor.replace('_', ' ') + '.'))
    results = (cec.result, fsw.result)
    if 'potentially_eligible' in results:
        overall = 'potential_pathway_identified'
    elif all(r == 'not_eligible' for r in results):
        overall = 'no_pathway_identified'
    else:
        overall = 'review_required'
    comparison = (f'CEC: {cec.result}; FSW: {fsw.result}. '
                  'Results are independent preliminary screens; do not rank pathways or imply an invitation.')
    return UnifiedAssessment(applicant_id=p.applicant_id, as_of=as_of,
                             overall_status=overall, programs={'cec': cec, 'fsw': fsw},
                             evidence_checklist=checklist, comparison=comparison,
                             audit={'ruleset': RULESET, 'evaluated_as_of': as_of.isoformat(),
                                    'program_rulesets': {'cec': cec.ruleset, 'fsw': fsw.ruleset},
                                    'persistence': 'response_only_not_stored'})
