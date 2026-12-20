"""Local single-user prototype case workspace. Not production-grade PII storage."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Depends
from .security import require_identity, require_role, security_event
from fastapi.responses import Response
from pydantic import BaseModel, Field, ConfigDict
from .models import ApplicantProfile, IntakeResponse
from .intake import next_questions
from .fsw import FSWDetails
from .unified import UnifiedRequest, assess_all
from .review_models import CreateReviewRequest, ReviewTransitionRequest
from .review_workflow import can_transition

router = APIRouter(prefix='/v1/workspace', tags=['Professional workspace (authenticated prototype)'], dependencies=[Depends(require_identity)])

def now():
    return datetime.now(timezone.utc).isoformat()

def db_path():
    return Path(os.environ.get('IMMIGRATION_DB_PATH', 'data/workspace.sqlite3'))

@contextmanager
def connection():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    from .security import init as init_auth
    init_auth(conn)
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS cases (
            id TEXT PRIMARY KEY, applicant_id TEXT NOT NULL, profile_json TEXT NOT NULL,
            fsw_json TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS assessments (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            created_at TEXT NOT NULL, assessment_json TEXT NOT NULL, ruleset TEXT NOT NULL,
            input_sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS assessment_reviews (
            id TEXT PRIMARY KEY,
            assessment_id TEXT NOT NULL REFERENCES assessments(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'in_review', 'approved', 'rejected')),
            reviewer_notes TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
            reviewer_id TEXT REFERENCES users(id),
            reviewed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_assessment_reviews_assessment
            ON assessment_reviews(assessment_id);
        CREATE TABLE IF NOT EXISTS evidence (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            label TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            document_type TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL,
            reviewer_notes TEXT NOT NULL, verified_at TEXT, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id),
            occurred_at TEXT NOT NULL, event_type TEXT NOT NULL, details_json TEXT NOT NULL
        );
    ''')
    # Add owner to legacy SQLite cases without deleting existing records.
    columns = {r[1] for r in conn.execute('PRAGMA table_info(cases)')}
    if 'owner_id' not in columns:
        conn.execute('ALTER TABLE cases ADD COLUMN owner_id TEXT')
    if 'tenant_id' not in columns:
        conn.execute('ALTER TABLE cases ADD COLUMN tenant_id TEXT')
    if conn.execute('SELECT 1 FROM cases WHERE tenant_id IS NULL LIMIT 1').fetchone():
        conn.execute('UPDATE cases SET tenant_id=? WHERE tenant_id IS NULL', (__import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT,))
    if 'consent_withdrawn_at' not in columns:
        conn.execute('ALTER TABLE cases ADD COLUMN consent_withdrawn_at TEXT')
    if 'consent_withdrawn_by' not in columns:
        conn.execute('ALTER TABLE cases ADD COLUMN consent_withdrawn_by TEXT')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_cases_tenant ON cases(tenant_id)')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

class CaseInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profile: ApplicantProfile
    fsw: FSWDetails = Field(default_factory=FSWDetails)

class CaseUpdate(CaseInput):
    expected_version: int = Field(ge=1)

class ConsentWithdrawalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_version: int = Field(ge=1)


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str = Field(min_length=1, max_length=200)
    status: Literal['missing', 'requested', 'submitted', 'verified', 'rejected'] = 'missing'
    notes: str = Field(default='', max_length=2000)

class EvidenceUpdate(EvidenceInput):
    pass

def require_consent(profile):
    if not profile.consent_to_process:
        raise HTTPException(422, 'Explicit consent_to_process=true required to save a case.')

def require_active_case_consent(case):
    """Block applicant-processing mutations after consent withdrawal.

    Call only after get_case_row() has enforced tenant and case access.
    Administrative revocation, audit, retention, and deletion remain
    separate from this processing guard.
    """
    if case['consent_withdrawn_at'] is not None:
        raise HTTPException(
            409,
            'Consent withdrawn: applicant processing is disabled',
        )

    profile = ApplicantProfile.model_validate_json(case['profile_json'])
    if not profile.consent_to_process:
        raise HTTPException(
            409,
            'Active applicant consent is required for processing',
        )


def event(conn, case_id, kind, details):
    conn.execute('INSERT INTO events(case_id,occurred_at,event_type,details_json) VALUES(?,?,?,?)',
                 (case_id, now(), kind, json.dumps(details, sort_keys=True)))

def get_case_row(conn, case_id, identity=None):
    row = conn.execute('SELECT * FROM cases WHERE id=?', (case_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Case not found')
    if identity is not None and row['tenant_id'] != identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT):
        raise HTTPException(404, 'Case not found')
    if identity is not None and identity['role'] != 'admin' and row['owner_id'] != identity['id']:
        grant = conn.execute('SELECT 1 FROM case_grants WHERE case_id=? AND user_id=?', (case_id, identity['id'])).fetchone()
        if not grant:
            # Write the denial in a separate transaction so the request rollback cannot erase it.
            from .security import connect as security_connect
            with security_connect() as audit_conn:
                security_event(audit_conn, 'case_access_denied', identity['id'], case_id)
                audit_conn.commit()
            raise HTTPException(404, 'Case not found')
    return row

def case_view(row):
    return {'id':row['id'], 'version':row['version'], 'created_at':row['created_at'],
            'updated_at':row['updated_at'], 'profile':json.loads(row['profile_json']),
            'fsw':json.loads(row['fsw_json'])}

@router.post('/cases', status_code=201)
def create_case(body: CaseInput, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    require_consent(body.profile)
    case_id, timestamp = str(uuid4()), now()
    with connection() as conn:
        conn.execute('INSERT INTO cases(id,applicant_id,profile_json,fsw_json,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
                     (case_id, body.profile.applicant_id, body.profile.model_dump_json(),
                      body.fsw.model_dump_json(), 1, timestamp, timestamp))
        conn.execute('UPDATE cases SET owner_id=?, tenant_id=? WHERE id=?', (identity['id'],identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT),case_id))
        event(conn, case_id, 'case_created', {'version':1, 'actor_id':identity['id']})
        return case_view(get_case_row(conn, case_id, identity))

@router.get('/cases')
def list_cases(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), identity=Depends(require_identity)):
    with connection() as conn:
        rows = conn.execute("SELECT id, applicant_id, version, created_at, updated_at FROM cases WHERE tenant_id=? AND (? = 'admin' OR owner_id=? OR EXISTS (SELECT 1 FROM case_grants g WHERE g.case_id=cases.id AND g.user_id=?)) ORDER BY created_at DESC, id LIMIT ? OFFSET ?", (identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT),identity['role'],identity['id'],identity['id'],limit,offset)).fetchall()
        return {'items':[dict(r) for r in rows], 'limit':limit, 'offset':offset}


@router.get('/retention-preview')
def retention_preview(
    days: int = Query(..., ge=1, le=36500),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    identity=Depends(require_identity),
):
    """Preview inactive cases belonging to the authenticated tenant."""
    require_role(identity, 'admin')

    as_of = datetime.now(timezone.utc)
    cutoff = as_of - timedelta(days=days)
    def utc_timestamp(value):
        try:
            timestamp = datetime.fromisoformat(value)
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError('Timezone required')
            return timestamp.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError) as exc:
            raise ValueError('Invalid case timestamp') from exc

    with connection() as conn:
        conn.create_function(
            'retention_utc_timestamp', 1, utc_timestamp
        )

        # Pin validation, counting, and pagination to one SQLite
        # read snapshot without acquiring a reserved writer lock.
        conn.execute('BEGIN DEFERRED')

        try:
            # Validate all tenant timestamps without fetching each row
            # into Python. SQLite invokes the validation function.
            conn.execute(
                '''
                SELECT COUNT(retention_utc_timestamp(updated_at))
                FROM cases
                WHERE tenant_id=?
                ''',
                (identity['tenant_id'],),
            ).fetchone()

            total = conn.execute(
                """
                SELECT COUNT(*)
                FROM cases
                WHERE tenant_id=?
                  AND retention_utc_timestamp(updated_at) <= ?
                """,
                (identity['tenant_id'], cutoff.isoformat()),
            ).fetchone()[0]

            rows = conn.execute(
                """
                SELECT id,
                       retention_utc_timestamp(updated_at) AS utc_updated_at
                FROM cases
                WHERE tenant_id=?
                  AND retention_utc_timestamp(updated_at) <= ?
                ORDER BY utc_updated_at ASC, id ASC
                LIMIT ? OFFSET ?
                """,
                (
                    identity['tenant_id'],
                    cutoff.isoformat(),
                    limit,
                    offset,
                ),
            ).fetchall()

        except (ValueError, __import__('sqlite3').OperationalError) as exc:
            raise HTTPException(
                500, 'Invalid case timestamp'
            ) from exc

    # Record access only after the consistent read snapshot finishes.
    # Audit failure must prevent a successful preview response.
    with connection() as audit_conn:
        security_event(
            audit_conn,
            'retention_preview_accessed',
            identity['id'],
            details=json.dumps(
                {
                    'days': days,
                    'limit': limit,
                    'offset': offset,
                    'candidate_count': total,
                },
                sort_keys=True,
            ),
        )

    return {
        'threshold_days': days,
        'as_of': as_of.isoformat(),
        'cutoff': cutoff.isoformat(),
        'candidate_count': total,
        'limit': limit,
        'offset': offset,
        'candidates': [
            {
                'case_id': row['id'],
                'updated_at': row['utc_updated_at'],
            }
            for row in rows
        ],
    }


@router.delete('/cases/{case_id}')
def delete_case(
    case_id: str,
    confirm: str = Query(...),
    identity=Depends(require_identity),
):
    require_role(identity, 'admin')
    if confirm != 'DELETE':
        raise HTTPException(422, 'Explicit confirm=DELETE required')

    with connection() as conn:
        # Serialize concurrent writers before validating the case.
        conn.execute('BEGIN IMMEDIATE')
        get_case_row(conn, case_id, identity)

        # Remove professional reviews before their parent assessments.
        conn.execute(
            '''
            DELETE FROM assessment_reviews
            WHERE assessment_id IN (
                SELECT id FROM assessments WHERE case_id=?
            )
            ''',
            (case_id,),
        )

        # Remove case-dependent records before deleting the parent.
        for table in (
            'assessments',
            'evidence',
            'documents',
            'events',
            'case_grants',
        ):
            conn.execute(
                f'DELETE FROM {table} WHERE case_id=?',
                (case_id,),
            )

        conn.execute(
            'DELETE FROM cases WHERE id=? AND tenant_id=?',
            (case_id, identity['tenant_id']),
        )

        # Store only the case identifier and actor, never applicant content.
        # Audit failure rolls back the entire deletion transaction.
        security_event(conn, 'case_deleted', identity['id'], case_id)

    return {'status': 'deleted', 'case_id': case_id}


@router.get('/cases/{case_id}')
def read_case(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        return case_view(get_case_row(conn, case_id, identity))

@router.get('/cases/{case_id}/intake', response_model=IntakeResponse)
def case_intake_status(case_id: str, identity=Depends(require_identity)):
    # Reuse case visibility checks, including tenant and grant restrictions.
    with connection() as conn:
        row = get_case_row(conn, case_id, identity)
        profile = ApplicantProfile.model_validate_json(row['profile_json'])
        return next_questions(profile)


@router.put('/cases/{case_id}')
def update_case(case_id: str, body: CaseUpdate, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    require_consent(body.profile)
    with connection() as conn:
        old = get_case_row(conn, case_id, identity)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        if body.expected_version != old['version']:
            raise HTTPException(409, 'Stale version: refresh case before updating')
        if old['consent_withdrawn_at'] is not None:
            raise HTTPException(409, 'Consent withdrawn: ordinary updates are disabled')
        version = old['version'] + 1
        conn.execute('UPDATE cases SET applicant_id=?, profile_json=?, fsw_json=?, version=?, updated_at=? WHERE id=?',
                     (body.profile.applicant_id, body.profile.model_dump_json(), body.fsw.model_dump_json(), version, now(), case_id))
        event(conn, case_id, 'case_updated', {'from_version':old['version'], 'to_version':version})
        return case_view(get_case_row(conn, case_id, identity))

@router.post('/cases/{case_id}/consent/withdraw')
def withdraw_case_consent(
    case_id: str,
    body: ConsentWithdrawalRequest,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with connection() as conn:
        # Check access before locking so denied-access auditing can write.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Reload under the write lock to prevent stale case state.
        case = get_case_row(conn, case_id, identity)

        if identity['role'] != 'admin' and case['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')

        if body.expected_version != case['version']:
            raise HTTPException(409, 'Stale version: refresh case before updating')

        if case['consent_withdrawn_at'] is not None:
            raise HTTPException(409, 'Consent already withdrawn')

        profile = ApplicantProfile.model_validate_json(case['profile_json'])
        if not profile.consent_to_process:
            raise HTTPException(409, 'Consent is not active')

        profile.consent_to_process = False
        timestamp = now()
        new_version = case['version'] + 1

        conn.execute(
            """
            UPDATE cases
            SET profile_json=?, consent_withdrawn_at=?,
                consent_withdrawn_by=?, version=?, updated_at=?
            WHERE id=?
            """,
            (
                profile.model_dump_json(),
                timestamp,
                identity['id'],
                new_version,
                timestamp,
                case_id,
            ),
        )

        event(
            conn,
            case_id,
            'consent_withdrawn',
            {'from_version': case['version'], 'to_version': new_version},
        )
        security_event(conn, 'consent_withdrawn', identity['id'], case_id)

        return {
            'case_id': case_id,
            'version': new_version,
            'consent_withdrawn_at': timestamp,
            'consent_withdrawn_by': identity['id'],
        }


@router.post('/cases/{case_id}/assessments', status_code=201)
def run_assessment(case_id: str, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    with connection() as conn:
        row = get_case_row(conn, case_id, identity)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        profile = ApplicantProfile.model_validate_json(row['profile_json'])
        require_consent(profile)
        fsw = FSWDetails.model_validate_json(row['fsw_json'])
        result = assess_all(UnifiedRequest(profile=profile, fsw=fsw))
        payload = result.model_dump(mode='json')
        # The standalone engines return response-only audits. This snapshot is persisted.
        payload['audit']['persistence'] = 'workspace_assessment_snapshot_stored'
        for program in payload['programs'].values():
            program['audit']['persistence'] = 'embedded_in_workspace_assessment_snapshot'
        fingerprint = hashlib.sha256(json.dumps({'profile':profile.model_dump(mode='json'), 'fsw':fsw.model_dump(mode='json')}, sort_keys=True).encode()).hexdigest()
        assessment_id, timestamp = str(uuid4()), now()
        conn.execute('INSERT INTO assessments VALUES(?,?,?,?,?,?)',
                     (assessment_id, case_id, timestamp, json.dumps(payload), result.ruleset, fingerprint))
        event(conn, case_id, 'assessment_created', {'assessment_id':assessment_id, 'case_version':row['version'], 'ruleset':result.ruleset})
        return {'id':assessment_id, 'case_id':case_id, 'case_version':row['version'], 'created_at':timestamp, 'input_sha256':fingerprint, 'assessment':payload}


# Sprint 22D: human professional review of stored assessment snapshots.

@router.post(
    '/cases/{case_id}/assessments/{assessment_id}/reviews',
    status_code=201,
)
def create_assessment_review(
    case_id: str,
    assessment_id: str,
    body: CreateReviewRequest,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)

        assessment = conn.execute(
            'SELECT id FROM assessments WHERE id=? AND case_id=?',
            (assessment_id, case_id),
        ).fetchone()

        if assessment is None:
            raise HTTPException(404, 'Assessment not found')

        review_id = str(uuid4())
        timestamp = now()

        conn.execute(
            """INSERT INTO assessment_reviews
               (id, assessment_id, status, reviewer_notes,
                version, created_at, updated_at)
               VALUES (?, ?, 'draft', ?, 1, ?, ?)""",
            (review_id, assessment_id, body.reviewer_notes,
             timestamp, timestamp),
        )

        event(conn, case_id, 'assessment_review_created', {
            'assessment_id': assessment_id,
            'review_id': review_id,
        })

        return {
            'id': review_id,
            'case_id': case_id,
            'assessment_id': assessment_id,
            'status': 'draft',
            'version': 1,
            'reviewer_notes': body.reviewer_notes,
            'reviewer_id': None,
            'reviewed_at': None,
        }



@router.get('/cases/{case_id}/assessments/{assessment_id}/reviews')
def list_assessment_reviews(
    case_id: str,
    assessment_id: str,
    identity=Depends(require_identity),
):
    with connection() as conn:
        get_case_row(conn, case_id, identity)

        assessment = conn.execute(
            'SELECT id FROM assessments WHERE id=? AND case_id=?',
            (assessment_id, case_id),
        ).fetchone()

        if assessment is None:
            raise HTTPException(404, 'Assessment not found')

        rows = conn.execute(
            """SELECT id, assessment_id, status, version,
                      reviewer_notes, reviewer_id, reviewed_at,
                      created_at, updated_at
               FROM assessment_reviews
               WHERE assessment_id=?
               ORDER BY created_at DESC, id DESC""",
            (assessment_id,),
        ).fetchall()

        return {
            'case_id': case_id,
            'assessment_id': assessment_id,
            'reviews': [dict(row) for row in rows],
        }



@router.post(
    '/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/transition'
)
def transition_assessment_review(
    case_id: str,
    assessment_id: str,
    review_id: str,
    body: ReviewTransitionRequest,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with connection() as conn:
        # Check access before locking so denied-access auditing can write.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Reload under the write lock to prevent stale case state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)


        row = conn.execute(
            """SELECT r.status, r.version
               FROM assessment_reviews AS r
               JOIN assessments AS a ON a.id = r.assessment_id
               WHERE r.id=? AND r.assessment_id=? AND a.case_id=?""",
            (review_id, assessment_id, case_id),
        ).fetchone()

        if row is None:
            raise HTTPException(404, 'Review not found')

        if row['version'] != body.expected_version:
            raise HTTPException(
                409, 'Stale review version: refresh before updating'
            )

        if not can_transition(row['status'], body.status):
            raise HTTPException(409, 'Invalid review status transition')

        final = body.status in ('approved', 'rejected')
        timestamp = now()

        conn.execute(
            """UPDATE assessment_reviews
               SET status=?, version=version+1,
                   reviewer_id=?, reviewer_notes=?,
                   reviewed_at=?, updated_at=?
               WHERE id=?""",
            (
                body.status,
                identity['id'] if final else None,
                body.reviewer_notes,
                timestamp if final else None,
                timestamp,
                review_id,
            ),
        )

        event(conn, case_id, 'assessment_review_transitioned', {
            'assessment_id': assessment_id,
            'review_id': review_id,
            'from_status': row['status'],
            'to_status': body.status,
            'version': row['version'] + 1,
        })

        return {
            'id': review_id,
            'case_id': case_id,
            'assessment_id': assessment_id,
            'status': body.status,
            'version': row['version'] + 1,
            'reviewer_id': identity['id'] if final else None,
            'reviewer_notes': body.reviewer_notes,
            'reviewed_at': timestamp if final else None,
        }


@router.get('/cases/{case_id}/assessments')
def assessment_history(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        case = get_case_row(conn, case_id, identity)

        profile = ApplicantProfile.model_validate_json(case['profile_json'])
        fsw = FSWDetails.model_validate_json(case['fsw_json'])

        current_fingerprint = hashlib.sha256(
            json.dumps(
                {
                    'profile': profile.model_dump(mode='json'),
                    'fsw': fsw.model_dump(mode='json'),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()

        rows = conn.execute(
            'SELECT id, created_at, ruleset, input_sha256, assessment_json '
            'FROM assessments WHERE case_id=? '
            'ORDER BY created_at DESC, rowid DESC',
            (case_id,),
        ).fetchall()

        items = []
        for row in rows:
            saved_fingerprint = row['input_sha256']

            if not saved_fingerprint:
                freshness = 'unknown'
            elif saved_fingerprint == current_fingerprint:
                freshness = 'current'
            else:
                freshness = 'stale'

            items.append({
                'id': row['id'],
                'created_at': row['created_at'],
                'ruleset': row['ruleset'],
                'input_sha256': saved_fingerprint,
                'assessment': json.loads(row['assessment_json']),
                'freshness': freshness,
                'current_case_version': case['version'],
            })

        return {'items': items}

@router.post('/cases/{case_id}/evidence', status_code=201)
def add_evidence(case_id: str, body: EvidenceInput, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        evidence_id, timestamp = str(uuid4()), now()
        conn.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?)', (evidence_id, case_id, body.label, body.status, body.notes, timestamp, timestamp))
        event(conn, case_id, 'evidence_added', {'evidence_id':evidence_id, 'status':body.status})
        return {'id':evidence_id, 'case_id':case_id, **body.model_dump(), 'created_at':timestamp, 'updated_at':timestamp}

@router.get('/cases/{case_id}/evidence')
def list_evidence(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        get_case_row(conn, case_id, identity)
        return {'items':[dict(r) for r in conn.execute('SELECT * FROM evidence WHERE case_id=? ORDER BY created_at, id', (case_id,))]}

@router.put('/cases/{case_id}/evidence/{evidence_id}')
def update_evidence(case_id: str, evidence_id: str, body: EvidenceUpdate, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        old = conn.execute('SELECT * FROM evidence WHERE id=? AND case_id=?', (evidence_id, case_id)).fetchone()
        if old is None:
            raise HTTPException(404, 'Evidence not found')
        conn.execute('UPDATE evidence SET label=?, status=?, notes=?, updated_at=? WHERE id=? AND case_id=?',
                     (body.label, body.status, body.notes, now(), evidence_id, case_id))
        event(conn, case_id, 'evidence_updated', {'evidence_id':evidence_id, 'from_status':old['status'], 'to_status':body.status})
        return dict(conn.execute('SELECT * FROM evidence WHERE id=?', (evidence_id,)).fetchone())

@router.get('/cases/{case_id}/audit')
def audit_events(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        get_case_row(conn, case_id, identity)
        return {'items':[{'id':r['id'], 'occurred_at':r['occurred_at'], 'event_type':r['event_type'], 'details':json.loads(r['details_json'])} for r in conn.execute('SELECT * FROM events WHERE case_id=? ORDER BY id', (case_id,))]}


# Sprint 7: document registry stores metadata only, not uploaded file bytes.
DocumentStatus = Literal['missing', 'requested', 'submitted', 'verified', 'rejected']

class DocumentInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    document_type: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    status: DocumentStatus = 'missing'
    reviewer_notes: str = Field(default='', max_length=2000)

class DocumentUpdate(DocumentInput):
    pass

def document_view(row):
    return dict(row)

@router.post('/cases/{case_id}/documents', status_code=201)
def create_document(case_id: str, body: DocumentInput, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        doc_id, timestamp = str(uuid4()), now()
        verified = timestamp if body.status == 'verified' else None
        conn.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?)',
                     (doc_id, case_id, body.document_type, body.title, body.status,
                      body.reviewer_notes, verified, timestamp, timestamp))
        event(conn, case_id, 'document_registered', {'document_id':doc_id, 'status':body.status})
        return document_view(conn.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone())

@router.get('/cases/{case_id}/documents')
def list_documents(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        get_case_row(conn, case_id, identity)
        return {'items':[document_view(r) for r in conn.execute(
            'SELECT * FROM documents WHERE case_id=? ORDER BY created_at,id',(case_id,))]}

@router.put('/cases/{case_id}/documents/{document_id}')
def review_document(case_id: str, document_id: str, body: DocumentUpdate, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        if identity['role'] != 'admin' and conn.execute('SELECT owner_id FROM cases WHERE id=?',(case_id,)).fetchone()['owner_id'] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')
        old = conn.execute('SELECT * FROM documents WHERE id=? AND case_id=?',
                           (document_id,case_id)).fetchone()
        if old is None:
            raise HTTPException(404,'Document not found')
        timestamp = now()
        verified = (old['verified_at'] or timestamp) if body.status == 'verified' else None
        conn.execute('UPDATE documents SET document_type=?, title=?, status=?, ' +
                     'reviewer_notes=?, verified_at=?, updated_at=? WHERE id=? AND case_id=?',
                     (body.document_type,body.title,body.status,body.reviewer_notes,
                      verified,timestamp,document_id,case_id))
        event(conn,case_id,'document_reviewed',{'document_id':document_id,
              'from_status':old['status'],'to_status':body.status})
        return document_view(conn.execute('SELECT * FROM documents WHERE id=?',(document_id,)).fetchone())

def latest_assessment(conn,case_id):
    row=conn.execute('SELECT * FROM assessments WHERE case_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1',
                     (case_id,)).fetchone()
    if row is None:
        raise HTTPException(409,'Create an assessment before generating checklist or report')
    return row, json.loads(row['assessment_json'])


@router.get('/cases/{case_id}/document-readiness')
def document_readiness(case_id: str, identity=Depends(require_identity)):
    from .document_readiness import summarize_document_readiness

    with connection() as conn:
        get_case_row(conn, case_id, identity)
        documents = [
            dict(row) for row in conn.execute(
                'SELECT status FROM documents WHERE case_id=?',
                (case_id,),
            )
        ]

    return {
        'case_id': case_id,
        **summarize_document_readiness(documents),
    }


@router.get('/cases/{case_id}/document-checklist')
def document_checklist(case_id: str, identity=Depends(require_identity)):
    with connection() as conn:
        get_case_row(conn,case_id,identity)
        snapshot, assessment=latest_assessment(conn,case_id)
        docs=[dict(r) for r in conn.execute('SELECT * FROM documents WHERE case_id=?',(case_id,))]
        items=[]
        for requirement in assessment.get('evidence_checklist',[]):
            # No auto-verification: evidence matching is a human task.
            items.append({'program':requirement['program'], 'criterion':requirement['criterion'],
                          'assessment_status':requirement['status'], 'action':requirement['action'],
                          'verification':'professional_review_required'})
        return {'assessment_id':snapshot['id'],'requirements':items,
                'registered_documents':docs,
                'notice':'Document records are not automatically mapped to or verified against assessment criteria.'}

@router.get('/cases/{case_id}/reports/latest.pdf')
def latest_report_pdf(case_id: str, identity=Depends(require_identity)):
    # No file stored on disk: generated from immutable saved assessment snapshot.
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.enums import TA_LEFT
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    with connection() as conn:
        case=get_case_row(conn,case_id,identity)
        snapshot,assessment=latest_assessment(conn,case_id)
        docs=[dict(r) for r in conn.execute('SELECT * FROM documents WHERE case_id=?',(case_id,))]
        reviews=[dict(r) for r in conn.execute(
            '''SELECT id, status, reviewer_id, reviewed_at, updated_at
               FROM assessment_reviews
               WHERE assessment_id=?
               ORDER BY updated_at DESC, id DESC''',
            (snapshot['id'],)
        ).fetchall()]
        # Only a pseudonymous applicant ID, never the complete applicant profile.
        applicant_id=case['applicant_id']
    buf=BytesIO()
    pdf=SimpleDocTemplate(buf, pagesize=(595,842), rightMargin=45,leftMargin=45,
                          topMargin=48,bottomMargin=48)
    styles=getSampleStyleSheet()
    body=styles['BodyText']
    story=[Paragraph('Preliminary Immigration Assessment',styles['Title']),
           Spacer(1,14),
           Paragraph('Applicant ID: '+escape(applicant_id),body),
           Paragraph('Assessment ID: '+escape(snapshot['id']),body),
           Paragraph('Assessment date: '+escape(str(assessment.get('as_of','unknown'))),body),
           Paragraph('Ruleset: '+escape(snapshot['ruleset']),body),
           Paragraph('Overall status: '+escape(assessment['overall_status']),body),
           Spacer(1,14),Paragraph('Program screening',styles['Heading2'])]
    for key,program in assessment['programs'].items():
        story.append(Paragraph(escape(key.upper())+': '+escape(program['result']),body))
        if key=='fsw':
            story.append(Paragraph('Confirmed FSW points: '+str(program['confirmed_points'])+
                                   '; maximum possible: '+str(program['maximum_possible_points']),body))
    story += [Spacer(1,12),Paragraph('Outstanding assessment evidence',styles['Heading2'])]
    checklist=assessment.get('evidence_checklist',[])
    for req in checklist:
        story.append(Paragraph(escape(req['program']+' / '+req['criterion']+': '+req['action']),body))
        story.append(Spacer(1,5))
    story += [Spacer(1,12),Paragraph('Registered document review',styles['Heading2'])]
    if not docs:
        story.append(Paragraph('No document metadata registered.',body))
    for d in docs:
        story.append(Paragraph(escape(d['document_type']+' - '+d['title']+' ['+d['status']+']'),body))
    story += [Spacer(1,14),Paragraph('Professional Review Status',styles['Heading2'])]
    if not reviews:
        story.append(Paragraph('No professional review recorded.',body))
    else:
        latest=reviews[0]
        story.append(Paragraph('Latest recorded review status: '+
                               escape(latest['status']),body))
        story.append(Paragraph('Recorded review count: '+str(len(reviews)),body))
        from collections import Counter
        review_counts = Counter(review['status'] for review in reviews)
        outcome_order = ('approved', 'rejected', 'in_review', 'draft')
        outcome_summary = '; '.join(
            status + ': ' + str(review_counts[status])
            for status in outcome_order
            if review_counts[status]
        )
        story.append(Paragraph('Review outcomes: '+escape(outcome_summary),body))
        if len(reviews)>1:
            story.append(Paragraph(
                'Multiple review records exist. The latest status does not '
                'represent unanimous professional approval.',body))
        if latest['reviewer_id']:
            story.append(Paragraph('Reviewer ID: '+
                                   escape(latest['reviewer_id']),body))
        if latest['reviewed_at']:
            story.append(Paragraph('Review date: '+
                                   escape(latest['reviewed_at']),body))
    story.append(Paragraph(
        'Internal professional review status only. Not an IRCC decision.',body))
    story += [Spacer(1,14),Paragraph('Audit and limitations',styles['Heading2']),
              Paragraph('Input SHA-256: '+escape(snapshot['input_sha256']),body),
              Paragraph('This report reflects a saved preliminary assessment snapshot. '
                        'Document metadata and statuses are not proof of authenticity. '
                        'No eligibility determination, legal opinion, CRS calculation or IRCC decision is made. '
                        'A licensed immigration professional must verify evidence and current rules.',body)]
    pdf.build(story)
    return Response(content=buf.getvalue(),media_type='application/pdf',
                    headers={'Content-Disposition':'attachment; filename="assessment-summary.pdf"',
                             'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

class CaseAssignment(BaseModel):
    owner_id: str = Field(min_length=1)

@router.put('/cases/{case_id}/owner')
def assign_case(case_id: str, body: CaseAssignment, identity=Depends(require_identity)):
    require_role(identity, 'admin')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        user = conn.execute('SELECT id FROM users WHERE id=? AND tenant_id=? AND active=1', (body.owner_id,identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT))).fetchone()
        if user is None:
            raise HTTPException(404, 'User not found')
        conn.execute('UPDATE cases SET owner_id=? WHERE id=?', (body.owner_id, case_id))
        event(conn, case_id, 'case_reassigned', {'actor_id':identity['id'], 'owner_id':body.owner_id})
        security_event(conn, 'case_reassigned', identity['id'], case_id)
        return {'case_id':case_id, 'owner_id':body.owner_id}

class CaseGrant(BaseModel):
    user_id: str = Field(min_length=1)

@router.post('/cases/{case_id}/grants', status_code=201)
def grant_case_access(case_id: str, body: CaseGrant, identity=Depends(require_identity)):
    require_role(identity, 'admin')
    with connection() as conn:
        # Audit denied access before acquiring SQLite's write lock.
        get_case_row(conn, case_id, identity)
        conn.execute('BEGIN IMMEDIATE')
        # Revalidate access and consent against locked, current state.
        case = get_case_row(conn, case_id, identity)
        require_active_case_consent(case)
        user=conn.execute('SELECT id FROM users WHERE id=? AND tenant_id=? AND active=1',(body.user_id,identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT))).fetchone()
        if not user:
            raise HTTPException(404, 'Active user not found')
        conn.execute('INSERT OR IGNORE INTO case_grants(case_id,user_id) VALUES(?,?)',(case_id,body.user_id))
        event(conn,case_id,'access_granted',{'actor_id':identity['id'],'user_id':body.user_id})
        security_event(conn,'case_access_granted',identity['id'],case_id)
        return {'case_id':case_id,'user_id':body.user_id,'access':'read_only'}

@router.delete('/cases/{case_id}/grants/{user_id}')
def revoke_case_access(case_id: str, user_id: str, identity=Depends(require_identity)):
    require_role(identity,'admin')
    with connection() as conn:
        get_case_row(conn,case_id,identity)
        conn.execute('DELETE FROM case_grants WHERE case_id=? AND user_id=? AND user_id IN (SELECT id FROM users WHERE tenant_id=?)',(case_id,user_id,identity.get('tenant_id', __import__('app.security',fromlist=['DEFAULT_TENANT']).DEFAULT_TENANT)))
        event(conn,case_id,'access_revoked',{'actor_id':identity['id'],'user_id':user_id})
        security_event(conn,'case_access_revoked',identity['id'],case_id)
        return {'status':'revoked'}
