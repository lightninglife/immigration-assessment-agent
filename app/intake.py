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
    if not profile.consent_to_process:
        return IntakeResponse(applicant_id=profile.applicant_id, questions=[Question(id='consent_to_process', field='consent_to_process', prompt='Has the applicant consented to processing their information for this assessment?', required=True, rationale='Consent is required before processing personal applicant data.')], completion_state='consent_required', warnings=[])

    questions = [Question(id=k, field=k, prompt=prompt, required=True, rationale=why) for k,prompt,why in BASE if getattr(profile,k) is None]
    if profile.education_country and profile.education_country.strip().lower() not in {'canada','ca'} and profile.eca_completed is None:
        questions.append(Question(id='eca_completed', field='eca_completed', prompt='Has an Educational Credential Assessment (ECA) been completed?', required=True, rationale='Foreign credentials may require an ECA for supported programs.'))
    if not profile.language_tests:
        questions.append(Question(id='language_tests', field='language_tests', prompt='Provide official language test details, if available.', required=True, rationale='Language test results are necessary for many economic immigration assessments.'))
    if not profile.work_experience:
        questions.append(Question(id='work_experience', field='work_experience', prompt='Provide paid work history, job duties and NOC codes if known.', required=True, rationale='Occupation and qualifying experience affect eligibility.'))
    if profile.canadian_work_experience_years is None:
        questions.append(Question(id='canadian_work_experience_years', field='canadian_work_experience_years', prompt='How many years of qualifying Canadian work experience does the applicant have?', required=True, rationale='Canadian work experience may affect eligibility and CRS.'))
    warnings=[]
    if profile.current_canadian_status in {'citizen','permanent_resident'}:
        warnings.append('Applicant indicates Canadian citizenship or permanent residence; confirm whether a PR assessment is appropriate.')
    if profile.language_tests:
        warnings.append('Language test validity, scoring and applicability have not been independently verified.')
    return IntakeResponse(applicant_id=profile.applicant_id, questions=questions, completion_state='in_progress' if questions else 'ready_for_review', warnings=warnings)
