from .models import ApplicantProfile, IntakeResponse, Question

BASE = [
    ('age', 'What is the applicant’s age?', 'Age can affect immigration assessments.'),
    ('country_of_citizenship', 'What is the applicant’s country of citizenship?', 'Citizenship can affect documentation and pathways.'),
    ('country_of_residence', 'Where does the applicant currently reside?', 'Residence helps establish context.'),
    ('marital_status', 'What is the applicant’s marital status?', 'Family composition can affect assessments.'),
    ('highest_education', 'What is the highest completed educational credential?', 'Education is relevant to many pathways.'),
    ('education_country', 'In which country was the highest credential obtained?', 'Foreign education may require an ECA.'),
    ('current_canadian_status', 'What is the applicant’s current Canadian immigration status?', 'Current status affects available options.'),
]

def next_questions(profile: ApplicantProfile) -> IntakeResponse:
    def q(field, prompt, rationale, required=True):
        return Question(id=field, field=field, prompt=prompt, required=required, rationale=rationale)

    if not profile.consent_to_process:
        return IntakeResponse(applicant_id=profile.applicant_id, questions=[q('consent_to_process', 'Has the applicant consented to processing their information for this assessment?', 'Consent is required before processing personal applicant data.')], completion_state='consent_required', warnings=[])

    questions = [q(k, prompt, why) for k, prompt, why in BASE if getattr(profile, k) is None]
    if profile.education_country and profile.education_country.strip().lower() not in {'canada', 'ca'} and profile.eca_completed is None:
        questions.append(q('eca_completed', 'Has an Educational Credential Assessment (ECA) been completed?', 'Foreign credentials may require an ECA for supported programs.'))
    if not profile.language_tests and profile.language_tests_status != 'none':
        questions.append(q('language_tests', 'Provide official language test details, if available; otherwise mark language_tests_status as none.', 'Language test results are necessary for many economic immigration assessments.'))
    if not profile.work_experience and profile.work_experience_status != 'none':
        questions.append(q('work_experience', 'Provide paid work history, job duties and NOC codes if known; otherwise mark work_experience_status as none.', 'Occupation and qualifying experience affect eligibility.'))
    if profile.canadian_work_experience_years is None:
        questions.append(q('canadian_work_experience_years', 'How many years of qualifying Canadian work experience does the applicant have?', 'Canadian work experience may affect eligibility and CRS.'))
    if profile.dependants_count is None:
        questions.append(q('dependants_count', 'How many dependants does the applicant have?', 'Dependants affect family composition and documentation.'))
    if profile.current_canadian_status in {'worker', 'student', 'visitor'} and profile.current_permit_expiry is None:
        questions.append(q('current_permit_expiry', 'What is the expiry date of the applicant’s current Canadian permit or status document?', 'Status document dates require professional verification.'))
    if profile.immigration_history_status == 'unknown' and not profile.immigration_history:
        questions.append(q('immigration_history_status', 'Does the applicant have any prior refusals, overstays or removals? Mark none if confirmed no.', 'Prior immigration events may require professional review.'))
    warnings = []
    if profile.current_canadian_status in {'citizen', 'permanent_resident'}:
        warnings.append('Applicant indicates Canadian citizenship or permanent residence; confirm whether a PR assessment is appropriate.')
    if profile.language_tests:
        warnings.append('Language test validity, scoring and applicability have not been independently verified.')
    if profile.work_experience_status == 'none':
        warnings.append('Applicant reports no work experience; economic immigration options may be limited, pending professional review.')
    if profile.language_tests_status == 'none':
        warnings.append('Applicant reports no language test; many economic programs require approved test results.')
    if profile.immigration_history:
        warnings.append('Immigration history events require professional review; no admissibility determination has been made.')
    return IntakeResponse(applicant_id=profile.applicant_id, questions=questions, completion_state='in_progress' if questions else 'ready_for_review', warnings=warnings)
