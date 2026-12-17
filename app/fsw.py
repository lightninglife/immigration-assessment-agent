"""Conservative Federal Skilled Worker preliminary assessment.

Unknown evidence is never silently awarded points. This is not a CRS calculator.
"""
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field
from .models import ApplicantProfile
from .cec import Finding
from .rules.language import check_language
from .rules.noc import verify_noc, NOC_VERSION
from .audit import build_audit

RULESET = 'FSW-screen-2026-12-17-v1'
SOURCES = [
 'https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/who-can-apply/federal-skilled-workers.html',
 'https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/documents/proof-funds.html',
]

class FSWDetails(BaseModel):
    """Additional evidence not represented by the shared Sprint 3 applicant model."""
    primary_noc: str | None = Field(default=None, pattern=r'^\d{5}$')
    continuous_primary_noc_year_verified: bool | None = None
    education_level_reviewed: Literal['secondary','one_year','two_year','bachelors','two_or_more','masters','doctorate'] | None = None
    education_evidence_reviewed: bool = False
    skilled_years_verified: float | None = Field(default=None, ge=0, le=60)
    # Per-skill official CLB/NCLC values only when independently checked against IRCC conversion tables.
    verified_first_language_clb: dict[Literal['listening','reading','writing','speaking'], int] | None = None
    first_language_clb_evidence_reviewed: bool = False
    verified_second_language_clb5: bool | None = None
    second_language_evidence_reviewed: bool = False
    valid_arranged_employment_reviewed: bool | None = None
    adaptability_points_reviewed: int | None = Field(default=None, ge=0, le=10)
    proof_of_funds_sufficient_reviewed: bool | None = None
    proof_of_funds_exempt_reviewed: bool | None = None

class FSWRequest(BaseModel):
    profile: ApplicantProfile
    fsw: FSWDetails = Field(default_factory=FSWDetails)

class PointFactor(BaseModel):
    factor: str
    awarded: int | None
    maximum: int
    explanation: str

class FSWAssessment(BaseModel):
    applicant_id: str
    program: Literal['FSW'] = 'FSW'
    ruleset: str = RULESET
    as_of: date
    result: Literal['potentially_eligible','not_eligible','insufficient_information']
    minimum_requirements: list[Finding]
    factors: list[PointFactor]
    confirmed_points: int
    maximum_possible_points: int
    pass_mark: int = 67
    sources: list[str] = Field(default_factory=lambda: SOURCES.copy())
    audit: dict = Field(default_factory=dict)
    disclaimer: str = 'Preliminary professional decision support only. Not an IRCC decision, CRS score, legal opinion, or invitation guarantee.'

EDUCATION = {'secondary':5,'one_year':15,'two_year':19,'bachelors':21,'two_or_more':22,'masters':23,'doctorate':25}

def assess_fsw(request: FSWRequest, as_of: date | None = None) -> FSWAssessment:
    p, x = request.profile, request.fsw
    as_of = as_of or date.today()
    checks: list[Finding] = []
    factors: list[PointFactor] = []
    evidence: dict = {'noc_registry':NOC_VERSION, 'fsw_inputs':x.model_dump(mode='json')}
    def requirement(name, status, explanation):
        checks.append(Finding(criterion=name,status=status,explanation=explanation))
    def points(name, score, maximum, explanation):
        factors.append(PointFactor(factor=name,awarded=score,maximum=maximum,explanation=explanation))

    if not p.consent_to_process:
        requirement('consent','needs_review','Consent absent; no assessment performed.')
        return FSWAssessment(applicant_id=p.applicant_id,as_of=as_of,result='insufficient_information',minimum_requirements=checks,factors=[],confirmed_points=0,maximum_possible_points=100)

    if p.intends_to_live_outside_quebec is True:
        requirement('residence_intent','met','Intention to live outside Quebec declared.')
    elif p.intends_to_live_outside_quebec is False:
        requirement('residence_intent','not_met','Applicant intends to live in Quebec.')
    else:
        requirement('residence_intent','needs_review','Residence intention missing.')
    requirement('admissibility','needs_review','Requires licensed professional and IRCC review; not automatically scored.')

    # Work: do not conflate cumulative skilled years with the one continuous primary-NOC year.
    matched = [w for w in p.work_experience if x.primary_noc and w.noc_code == x.primary_noc]
    noc = verify_noc(x.primary_noc)
    if p.work_experience_status == 'none' or x.continuous_primary_noc_year_verified is False:
        requirement('primary_occupation_work','not_met','No qualifying continuous primary-occupation year confirmed.')
    elif noc.status != 'met':
        requirement('primary_occupation_work','needs_review',noc.reason)
    elif x.continuous_primary_noc_year_verified is True and matched and any(w.paid and w.noc_duties_match is True for w in matched):
        requirement('primary_occupation_work','met','One continuous qualifying year confirmed by supplied professional-review flag; verify dated employment documents and 10-year window.')
    else:
        requirement('primary_occupation_work','needs_review','Confirm one continuous paid year, 1,560 capped hours, same primary NOC, within ten years, and matching duties.')

    if p.language_tests_status == 'none':
        requirement('language','not_met','No approved language test.')
    else:
        language_status, language_msg, language_evidence = check_language(p.language_tests,7,as_of)
        requirement('language',language_status,language_msg)
        evidence['language_minimum'] = language_evidence

    credentials = [c for c in p.education_credentials if c.completed is True]
    valid_credential = any(c.country.strip().lower() in ('canada','ca') or (c.eca_issue_date and c.eca_issue_date <= as_of and (as_of.year - c.eca_issue_date.year <= 5)) for c in credentials)
    # Simplified ECA date check is not a substitute for IRCC's exact five-year validity rules.
    if x.education_evidence_reviewed and x.education_level_reviewed is not None and (valid_credential or p.highest_education is not None):
        requirement('education','met','Completed Canadian credential or foreign ECA and equivalence marked reviewed; professional verification required.')
    elif valid_credential:
        requirement('education','needs_review','Completed credential supplied; confirm Canadian credential or ECA equivalence and exact ECA validity.')
    elif p.highest_education is None and not p.education_credentials:
        requirement('education','needs_review','No education documentation supplied.')
    else:
        requirement('education','needs_review','Confirm completed Canadian secondary or higher credential, or valid foreign ECA.')

    if x.proof_of_funds_exempt_reviewed is True or x.proof_of_funds_sufficient_reviewed is True:
        requirement('settlement_funds','met','Funds or exemption marked reviewed; recheck current IRCC thresholds and documentary evidence.')
    elif x.proof_of_funds_sufficient_reviewed is False and x.proof_of_funds_exempt_reviewed is False:
        requirement('settlement_funds','not_met','Neither sufficient funds nor an exemption confirmed.')
    else:
        requirement('settlement_funds','needs_review','Confirm current funds threshold for family size or valid exemption.')

    age = p.age
    if p.date_of_birth is not None:
        age = as_of.year - p.date_of_birth.year - ((as_of.month,as_of.day) < (p.date_of_birth.month,p.date_of_birth.day))
    age_score = None if age is None else (12 if 18 <= age <= 35 else max(0,47-age) if 36 <= age <= 46 else 0)
    points('age',age_score,12,'Age on assessment date; application-received date controls final IRCC points.')

    # Education score remains unknown until credential equivalence is independently verified.
    points('education',EDUCATION[x.education_level_reviewed] if x.education_evidence_reviewed and x.education_level_reviewed and any(f.criterion == 'education' and f.status == 'met' for f in checks) else None,25,'Reviewed Canadian credential or foreign ECA equivalency required.')

    years = x.skilled_years_verified
    work_score = None if years is None else (15 if years >= 6 else 13 if years >= 4 else 11 if years >= 2 else 9 if years >= 1 else 0)
    points('skilled_work',work_score,15,'Reviewed total qualifying skilled years; independent of continuous primary-NOC minimum.')

    clbs = x.verified_first_language_clb
    if x.first_language_clb_evidence_reviewed and clbs and set(clbs) == {'listening','reading','writing','speaking'} and all(0 <= v <= 12 for v in clbs.values()):
        first_score = sum(6 if v >= 9 else 5 if v == 8 else 4 if v == 7 else 0 for v in clbs.values())
        if any(v < 7 for v in clbs.values()):
            requirement('first_language_points','not_met','Reviewed first-language CLB below 7 in at least one ability.')
    else:
        first_score = None
    second_score = 4 if x.second_language_evidence_reviewed and x.verified_second_language_clb5 is True else 0 if x.second_language_evidence_reviewed and x.verified_second_language_clb5 is False else None
    lang_score = first_score + second_score if first_score is not None and second_score is not None else None
    points('official_languages',lang_score,28,'First language up to 24, second up to 4; requires separately reviewed per-skill CLB/NCLC evidence.')

    offer = x.valid_arranged_employment_reviewed
    points('arranged_employment',10 if offer is True else 0 if offer is False else None,10,'Valid offer requires separate IRCC criteria review; job_offer flag alone is insufficient.')
    points('adaptability',x.adaptability_points_reviewed,10,'Reviewed adaptability points, capped at 10; unreviewed claims receive no automatic points.')

    lower = sum(f.awarded or 0 for f in factors)
    upper = sum(f.awarded if f.awarded is not None else f.maximum for f in factors)
    mandatory = [f for f in checks if f.criterion != 'admissibility']
    if any(f.status == 'not_met' for f in mandatory) or upper < 67:
        result = 'not_eligible'
    elif all(f.status == 'met' for f in mandatory) and lower >= 67 and all(f.awarded is not None for f in factors):
        result = 'potentially_eligible'
    else:
        result = 'insufficient_information'
    evidence['points_bounds'] = {'confirmed':lower,'maximum_possible':upper}
    audit = build_audit(p,RULESET,as_of,checks,evidence)
    return FSWAssessment(applicant_id=p.applicant_id,as_of=as_of,result=result,minimum_requirements=checks,factors=factors,confirmed_points=lower,maximum_possible_points=upper,audit=audit)
