from datetime import date
from enum import Enum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

class MaritalStatus(str, Enum):
    single = 'single'
    married = 'married'
    common_law = 'common_law'
    separated = 'separated'
    divorced = 'divorced'
    widowed = 'widowed'

class LanguageTest(StrictModel):
    test_type: Literal['IELTS_GENERAL', 'CELPIP_GENERAL', 'PTE_CORE', 'TEF_CANADA', 'TCF_CANADA']
    test_date: date
    listening: float = Field(ge=0)
    reading: float = Field(ge=0)
    writing: float = Field(ge=0)
    speaking: float = Field(ge=0)
    tef_score_scale: Literal['legacy_equivalence', 'new_699'] | None = None

    @model_validator(mode='after')
    def check_score_ranges(self):
        # Format checks only, NOT conversion to CLB/NCLC or IRCC validity checks.
        maxima = {'IELTS_GENERAL': 9, 'CELPIP_GENERAL': 12, 'PTE_CORE': 90,
                  'TEF_CANADA': 699, 'TCF_CANADA': 699}
        maximum = maxima[self.test_type]
        for field in ('listening', 'reading', 'writing', 'speaking'):
            if getattr(self, field) > maximum:
                raise ValueError(f'{field} exceeds the configured range for {self.test_type}')
        return self

class WorkExperience(StrictModel):
    country: str = Field(min_length=2)
    noc_code: str | None = Field(default=None, pattern=r'^\d{5}$')
    job_title: str = Field(min_length=2)
    years: float = Field(ge=0, le=60)
    paid: bool = True
    authorized: bool | None = None
    physically_in_canada: bool | None = None
    canadian_employer: bool | None = None
    self_employed: bool | None = None
    full_time_student: bool | None = None
    noc_duties_match: bool | None = None
    duties: str | None = None
    hours_per_week: float | None = Field(default=None, ge=0, le=168)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode='after')
    def check_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError('end_date must not precede start_date')
        return self

class EducationCredential(StrictModel):
    level: Literal['secondary','one_year','two_year','bachelors','two_or_more','masters','doctorate']
    institution: str | None = None
    country: str = Field(min_length=2)
    completed: bool | None = None
    completion_date: date | None = None
    eca_organization: str | None = None
    eca_issue_date: date | None = None
    eca_reference: str | None = None

class ImmigrationHistoryEvent(StrictModel):
    country: str = Field(min_length=2)
    event_type: Literal['visa_refusal','permit_refusal','removal','overstay','other']
    event_date: date | None = None
    explanation: str | None = None

class CanadianConnections(StrictModel):
    job_offer: bool | None = None
    relatives_in_canada: bool | None = None
    provincial_nomination: bool | None = None
    provinces_of_interest: list[str] = Field(default_factory=list)

class ApplicantProfile(StrictModel):
    applicant_id: str = Field(min_length=1)
    age: int | None = Field(default=None, ge=16, le=110)
    date_of_birth: date | None = None
    country_of_citizenship: str | None = None
    country_of_residence: str | None = None
    marital_status: MaritalStatus | None = None
    dependants_count: int | None = Field(default=None, ge=0, le=30)
    highest_education: Literal['secondary','one_year','two_year','bachelors','two_or_more','masters','doctorate'] | None = None
    education_country: str | None = None
    eca_completed: bool | None = None
    education_credentials: list[EducationCredential] = Field(default_factory=list)
    language_tests: list[LanguageTest] = Field(default_factory=list)
    language_tests_status: Literal['unknown','none','provided'] = 'unknown'
    work_experience: list[WorkExperience] = Field(default_factory=list)
    work_experience_status: Literal['unknown','none','provided'] = 'unknown'
    canadian_work_experience_years: float | None = Field(default=None, ge=0, le=60)
    current_canadian_status: Literal['citizen','permanent_resident','worker','student','visitor','other','outside_canada'] | None = None
    current_permit_expiry: date | None = None
    immigration_history: list[ImmigrationHistoryEvent] = Field(default_factory=list)
    immigration_history_status: Literal['unknown','none','provided'] = 'unknown'
    canadian_connections: CanadianConnections = Field(default_factory=CanadianConnections)
    province_preference: list[str] = Field(default_factory=list)
    intends_to_live_outside_quebec: bool | None = None
    admissibility_reviewed: bool | None = None
    consent_to_process: bool = False

    @model_validator(mode='after')
    def check_collection_status(self):
        for name in ('language_tests', 'work_experience', 'immigration_history'):
            values = getattr(self, name)
            status = getattr(self, name + '_status')
            if status == 'none' and values:
                raise ValueError(f'{name}_status cannot be none when records are supplied')
            if status == 'provided' and not values:
                raise ValueError(f'{name}_status provided requires at least one record')
        return self

class AnswerSubmission(StrictModel):
    profile: ApplicantProfile

class Question(StrictModel):
    id: str
    prompt: str
    field: str
    required: bool
    rationale: str

class IntakeResponse(StrictModel):
    applicant_id: str
    questions: list[Question]
    completion_state: Literal['consent_required','in_progress','ready_for_review']
    warnings: list[str]
