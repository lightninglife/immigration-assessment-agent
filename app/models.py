from datetime import date
from enum import Enum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class MaritalStatus(str, Enum):
    single = 'single'
    married = 'married'
    common_law = 'common_law'
    separated = 'separated'
    divorced = 'divorced'
    widowed = 'widowed'

class LanguageTest(BaseModel):
    test_type: Literal['IELTS_GENERAL', 'CELPIP_GENERAL', 'PTE_CORE', 'TEF_CANADA', 'TCF_CANADA']
    test_date: date
    listening: float = Field(ge=0)
    reading: float = Field(ge=0)
    writing: float = Field(ge=0)
    speaking: float = Field(ge=0)

class WorkExperience(BaseModel):
    country: str = Field(min_length=2)
    noc_code: str | None = Field(default=None, pattern=r'^\d{5}$')
    job_title: str = Field(min_length=2)
    years: float = Field(ge=0, le=60)
    paid: bool = True
    authorized: bool | None = None

class ApplicantProfile(BaseModel):
    model_config = ConfigDict(extra='forbid')
    applicant_id: str = Field(min_length=1)
    age: int | None = Field(default=None, ge=16, le=110)
    country_of_citizenship: str | None = None
    country_of_residence: str | None = None
    marital_status: MaritalStatus | None = None
    highest_education: Literal['secondary','one_year','two_year','bachelors','two_or_more','masters','doctorate'] | None = None
    education_country: str | None = None
    eca_completed: bool | None = None
    language_tests: list[LanguageTest] = Field(default_factory=list)
    work_experience: list[WorkExperience] = Field(default_factory=list)
    canadian_work_experience_years: float | None = Field(default=None, ge=0, le=60)
    current_canadian_status: Literal['citizen','permanent_resident','worker','student','visitor','other','outside_canada'] | None = None
    province_preference: list[str] = Field(default_factory=list)
    consent_to_process: bool = False

class AnswerSubmission(BaseModel):
    profile: ApplicantProfile

class Question(BaseModel):
    id: str
    prompt: str
    field: str
    required: bool
    rationale: str

class IntakeResponse(BaseModel):
    applicant_id: str
    questions: list[Question]
    completion_state: Literal['consent_required','in_progress','ready_for_review']
    warnings: list[str]
