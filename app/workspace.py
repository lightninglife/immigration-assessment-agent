"""Local single-user prototype case workspace. Not production-grade PII storage."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ConfigDict
from .models import ApplicantProfile
from .fsw import FSWDetails
from .unified import UnifiedRequest, assess_all

router = APIRouter(prefix='/v1/workspace', tags=['Professional workspace (local prototype)'])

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
        CREATE TABLE IF NOT EXISTS evidence (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            label TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(id),
            occurred_at TEXT NOT NULL, event_type TEXT NOT NULL, details_json TEXT NOT NULL
        );
    ''')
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

def event(conn, case_id, kind, details):
    conn.execute('INSERT INTO events(case_id,occurred_at,event_type,details_json) VALUES(?,?,?,?)',
                 (case_id, now(), kind, json.dumps(details, sort_keys=True)))

def get_case_row(conn, case_id):
    row = conn.execute('SELECT * FROM cases WHERE id=?', (case_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Case not found')
    return row

def case_view(row):
    return {'id':row['id'], 'version':row['version'], 'created_at':row['created_at'],
            'updated_at':row['updated_at'], 'profile':json.loads(row['profile_json']),
            'fsw':json.loads(row['fsw_json'])}

@router.post('/cases', status_code=201)
def create_case(body: CaseInput):
    require_consent(body.profile)
    case_id, timestamp = str(uuid4()), now()
    with connection() as conn:
        conn.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?)',
                     (case_id, body.profile.applicant_id, body.profile.model_dump_json(),
                      body.fsw.model_dump_json(), 1, timestamp, timestamp))
        event(conn, case_id, 'case_created', {'version':1})
        return case_view(get_case_row(conn, case_id))

@router.get('/cases')
def list_cases(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    with connection() as conn:
        rows = conn.execute('SELECT id, applicant_id, version, created_at, updated_at FROM cases ORDER BY created_at DESC, id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        return {'items':[dict(r) for r in rows], 'limit':limit, 'offset':offset}

@router.get('/cases/{case_id}')
def read_case(case_id: str):
    with connection() as conn:
        return case_view(get_case_row(conn, case_id))

@router.put('/cases/{case_id}')
def update_case(case_id: str, body: CaseUpdate):
    require_consent(body.profile)
    with connection() as conn:
        old = get_case_row(conn, case_id)
        if body.expected_version != old['version']:
            raise HTTPException(409, 'Stale version: refresh case before updating')
        version = old['version'] + 1
        conn.execute('UPDATE cases SET applicant_id=?, profile_json=?, fsw_json=?, version=?, updated_at=? WHERE id=?',
                     (body.profile.applicant_id, body.profile.model_dump_json(), body.fsw.model_dump_json(), version, now(), case_id))
        event(conn, case_id, 'case_updated', {'from_version':old['version'], 'to_version':version})
        return case_view(get_case_row(conn, case_id))

@router.post('/cases/{case_id}/assessments', status_code=201)
def run_assessment(case_id: str):
    with connection() as conn:
        row = get_case_row(conn, case_id)
        profile = ApplicantProfile.model_validate_json(row['profile_json'])
        require_consent(profile)
        fsw = FSWDetails.model_validate_json(row['fsw_json'])
        result = assess_all(UnifiedRequest(profile=profile, fsw=fsw))
        payload = result.model_dump(mode='json')
        fingerprint = hashlib.sha256(json.dumps({'profile':profile.model_dump(mode='json'), 'fsw':fsw.model_dump(mode='json')}, sort_keys=True).encode()).hexdigest()
        assessment_id, timestamp = str(uuid4()), now()
        conn.execute('INSERT INTO assessments VALUES(?,?,?,?,?,?)',
                     (assessment_id, case_id, timestamp, json.dumps(payload), result.ruleset, fingerprint))
        event(conn, case_id, 'assessment_created', {'assessment_id':assessment_id, 'case_version':row['version'], 'ruleset':result.ruleset})
        return {'id':assessment_id, 'case_id':case_id, 'case_version':row['version'], 'created_at':timestamp, 'input_sha256':fingerprint, 'assessment':payload}

@router.get('/cases/{case_id}/assessments')
def assessment_history(case_id: str):
    with connection() as conn:
        get_case_row(conn, case_id)
        rows = conn.execute('SELECT id, created_at, ruleset, input_sha256, assessment_json FROM assessments WHERE case_id=? ORDER BY created_at DESC, rowid DESC', (case_id,)).fetchall()
        return {'items':[{'id':r['id'], 'created_at':r['created_at'], 'ruleset':r['ruleset'], 'input_sha256':r['input_sha256'], 'assessment':json.loads(r['assessment_json'])} for r in rows]}

@router.post('/cases/{case_id}/evidence', status_code=201)
def add_evidence(case_id: str, body: EvidenceInput):
    with connection() as conn:
        get_case_row(conn, case_id)
        evidence_id, timestamp = str(uuid4()), now()
        conn.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?)', (evidence_id, case_id, body.label, body.status, body.notes, timestamp, timestamp))
        event(conn, case_id, 'evidence_added', {'evidence_id':evidence_id, 'status':body.status})
        return {'id':evidence_id, 'case_id':case_id, **body.model_dump(), 'created_at':timestamp, 'updated_at':timestamp}

@router.get('/cases/{case_id}/evidence')
def list_evidence(case_id: str):
    with connection() as conn:
        get_case_row(conn, case_id)
        return {'items':[dict(r) for r in conn.execute('SELECT * FROM evidence WHERE case_id=? ORDER BY created_at, id', (case_id,))]}

@router.put('/cases/{case_id}/evidence/{evidence_id}')
def update_evidence(case_id: str, evidence_id: str, body: EvidenceUpdate):
    with connection() as conn:
        get_case_row(conn, case_id)
        old = conn.execute('SELECT * FROM evidence WHERE id=? AND case_id=?', (evidence_id, case_id)).fetchone()
        if old is None:
            raise HTTPException(404, 'Evidence not found')
        conn.execute('UPDATE evidence SET label=?, status=?, notes=?, updated_at=? WHERE id=? AND case_id=?',
                     (body.label, body.status, body.notes, now(), evidence_id, case_id))
        event(conn, case_id, 'evidence_updated', {'evidence_id':evidence_id, 'from_status':old['status'], 'to_status':body.status})
        return dict(conn.execute('SELECT * FROM evidence WHERE id=?', (evidence_id,)).fetchone())

@router.get('/cases/{case_id}/audit')
def audit_events(case_id: str):
    with connection() as conn:
        get_case_row(conn, case_id)
        return {'items':[{'id':r['id'], 'occurred_at':r['occurred_at'], 'event_type':r['event_type'], 'details':json.loads(r['details_json'])} for r in conn.execute('SELECT * FROM events WHERE case_id=? ORDER BY id', (case_id,))]}
