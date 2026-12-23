import os
if os.getenv('IMMIGRATION_ENV', 'development').lower() != 'development':
    raise RuntimeError('Production deployment is intentionally blocked until security review and deployment controls are complete')

from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        if os.getenv("IMMIGRATION_PG_PILOT_ENABLED") == "1":
            from .postgres_workspace import shutdown_manager_provider
            await run_in_threadpool(shutdown_manager_provider)

from .models import ApplicantProfile, IntakeResponse
from .intake import next_questions

app = FastAPI(lifespan=lifespan, title='Canadian Immigration Assessment Agent', version='0.1.0', description='Prototype intake API for authorized professional review. No immigration advice or eligibility determinations.')

@app.get('/health')
def health():
    return {'status':'ok'}

@app.post('/v1/intake/next', response_model=IntakeResponse)
def intake_next(profile: ApplicantProfile):
    return next_questions(profile)

from .cec import CECAssessment, assess_cec

@app.post('/v1/assessment/cec', response_model=CECAssessment)
def cec_assessment(profile: ApplicantProfile):
    return assess_cec(profile)

from .fsw import FSWRequest, FSWAssessment, assess_fsw

@app.post('/v1/assessment/fsw', response_model=FSWAssessment)
def fsw_assessment(request: FSWRequest):
    return assess_fsw(request)

from .unified import UnifiedRequest, UnifiedAssessment, assess_all

@app.post('/v1/assessment/all', response_model=UnifiedAssessment)
def unified_assessment(request: UnifiedRequest):
    return assess_all(request)

from .workspace import router as workspace_router
app.include_router(workspace_router)

from .auth_api import router as auth_router
app.include_router(auth_router)

@app.middleware('http')
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    return response

# Sprint 14B: explicitly opt-in, isolated PostgreSQL pilot endpoints.
if os.getenv('IMMIGRATION_PG_PILOT_ENABLED') == '1':
    from .postgres_workspace import router as postgres_pilot_router
    app.include_router(postgres_pilot_router)

# Sprint 24G browser workspace.
from .browser_routes import router as browser_router
app.include_router(browser_router)
