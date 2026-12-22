"""Sprint 14B opt-in PostgreSQL case pilot. Does not replace SQLite routes.

Only fictional data. Authentication remains SQLite-backed; verified identity supplies
server-side tenant UUID. RLS applies to all pilot case operations.
"""

from typing import Literal
import csv
import io
import json
import hashlib
import os
from uuid import UUID, uuid4
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from .security import require_identity, require_role
from .review_models import CreateReviewRequest, ReviewTransitionRequest
from .workspace import CaseInput, CaseUpdate, ConsentWithdrawalRequest, DocumentInput, DocumentUpdate, require_consent
from .postgres_adapter import PostgresRLSAdapter, validated_tenant_id
from .models import ApplicantProfile
from .fsw import FSWDetails
from .unified import UnifiedRequest, assess_all

router = APIRouter(prefix='/v1/postgres-pilot', tags=['PostgreSQL case pilot (fictional data only)'])

@lru_cache(maxsize=1)
def adapter():
    from psycopg_pool import ConnectionPool
    url = os.environ.get('IMMIGRATION_PG_PILOT_DATABASE_URL')
    if not url:
        raise RuntimeError('PostgreSQL pilot is not configured')
    # The restricted login must have NO BYPASSRLS, and must not own tables.
    pool = ConnectionPool(conninfo=url, min_size=1, max_size=5, kwargs={'autocommit': False})
    return PostgresRLSAdapter(pool)

def manager_provider():
    """Return the fixed, explicitly configured tenant manager."""
    from pathlib import Path

    config_path = os.environ.get(
        "IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE"
    )

    if not config_path:
        raise RuntimeError(
            "PostgreSQL tenant manager provider is not configured"
        )

    if not os.path.isabs(config_path):
        raise RuntimeError(
            "PostgreSQL manager credential path must be absolute"
        )

    components = config_path.split(os.sep)[1:]

    if not components or any(
        component in ("", ".", "..")
        for component in components
    ):
        raise RuntimeError(
            "PostgreSQL manager credential path is noncanonical; "
            "directory traversal is not permitted"
        )

    configured_path = config_path

    with _manager_lock:
        if _manager_shutdown_failed[0]:
            raise RuntimeError(
                "PostgreSQL manager shutdown failed; "
                "manual recovery and application restart required"
            )

        if _manager_config_path[0] is not None:
            if _manager_config_path[0] != configured_path:
                raise RuntimeError(
                    "PostgreSQL manager configuration path changed; "
                    "application restart required"
                )

        manager = _configured_manager(configured_path)
        _manager_config_path[0] = configured_path
        _manager_instance[0] = manager
        return manager


from threading import RLock

_manager_lock = RLock()
_manager_config_path = [None]
_manager_instance = [None]
_manager_shutdown_failed = [False]


@lru_cache(maxsize=1)
def _configured_manager(config_path):
    """Load one explicit credential mapping and reuse its pools."""
    import errno
    import json
    import os
    import stat
    from contextlib import ExitStack

    from .tenant_connection_manager import TenantConnectionManager

    try:
        if not all(
            hasattr(os, flag)
            for flag in ("O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC")
        ):
            raise RuntimeError(
                "Secure credential-file opening is not supported"
            )

        if not os.path.isabs(config_path):
            raise RuntimeError(
                "PostgreSQL manager credential path must be absolute"
            )

        components = config_path.split(os.sep)[1:]

        if any(
            component in ("", ".", "..")
            for component in components
        ):
            raise RuntimeError(
                "PostgreSQL manager credential path is noncanonical; "
                "directory traversal is not permitted"
            )

        if not components or not components[-1]:
            raise RuntimeError(
                "PostgreSQL manager credential path is invalid"
            )

        directory_flags = (
            os.O_RDONLY | os.O_DIRECTORY |
            os.O_NOFOLLOW | os.O_CLOEXEC
        )
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC

        with ExitStack() as stack:
            directory_fd = os.open(os.sep, directory_flags)
            stack.callback(os.close, directory_fd)

            for component in components[:-1]:
                try:
                    next_fd = os.open(
                        component,
                        directory_flags,
                        dir_fd=directory_fd,
                    )
                except OSError as exc:
                    if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise RuntimeError(
                            "PostgreSQL manager credential path "
                            "contains a symlink or non-directory parent"
                        ) from exc
                    raise

                stack.callback(os.close, next_fd)

                directory_info = os.fstat(next_fd)
                directory_mode = directory_info.st_mode
                directory_owner = directory_info.st_uid

                trusted_owner = directory_owner in (0, os.geteuid())
                writable_by_others = bool(directory_mode & 0o022)
                trusted_sticky_directory = (
                    directory_owner == 0
                    and stat.S_IMODE(directory_mode) == 0o1777
                )

                if not trusted_owner or (
                    writable_by_others
                    and not trusted_sticky_directory
                ):
                    raise RuntimeError(
                        "PostgreSQL manager credential directory permissions "
                        "or ownership are unsafe"
                    )

                directory_fd = next_fd

            try:
                fd = os.open(
                    components[-1],
                    file_flags,
                    dir_fd=directory_fd,
                )
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise RuntimeError(
                        "PostgreSQL manager credentials symlink rejected"
                    ) from exc
                raise

            with os.fdopen(fd, "r", encoding="utf-8") as handle:
                info = os.fstat(handle.fileno())

                if not stat.S_ISREG(info.st_mode):
                    raise RuntimeError(
                        "PostgreSQL manager configuration must be a regular file"
                    )

                if info.st_mode & 0o077:
                    raise RuntimeError(
                        "PostgreSQL manager configuration permissions are unsafe"
                    )

                if info.st_uid != os.geteuid():
                    raise RuntimeError(
                        "PostgreSQL manager configuration owner is unsafe"
                    )

                credentials = json.load(handle)

        if not isinstance(credentials, dict) or not credentials:
            raise ValueError(
                "PostgreSQL manager credentials must be a nonempty mapping"
            )

        required = {"host", "port", "dbname", "user", "password"}

        for tenant_id, config in credentials.items():
            validated_tenant_id(tenant_id)

            if not isinstance(config, dict):
                raise ValueError(
                    "PostgreSQL manager credentials contain invalid entries"
                )

            if not required.issubset(config):
                raise ValueError(
                    "PostgreSQL manager credentials are incomplete"
                )

            if any(
                not isinstance(config[key], str) or not config[key]
                for key in ("host", "dbname", "user", "password")
            ):
                raise ValueError(
                    "PostgreSQL manager credentials contain invalid values"
                )

            if (
                not isinstance(config["port"], int)
                or isinstance(config["port"], bool)
                or not 1 <= config["port"] <= 65535
            ):
                raise ValueError(
                    "PostgreSQL manager configuration has invalid port"
                )

        return TenantConnectionManager(
            credentials,
            max_size=1,
            max_tenant_pools=len(credentials),
            max_connections=len(credentials),
        )

    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            "PostgreSQL manager configuration could not be loaded"
        ) from exc


def shutdown_manager_provider():
    """Close manager, retaining failed cleanup state for diagnostics."""
    with _manager_lock:
        if _manager_shutdown_failed[0]:
            raise RuntimeError(
                "PostgreSQL manager shutdown previously failed; "
                "manual recovery and application restart required"
            )

        manager = _manager_instance[0]

        if manager is not None:
            try:
                manager.close()
            except BaseException:
                _manager_shutdown_failed[0] = True
                raise

        _manager_instance[0] = None
        _manager_config_path[0] = None
        _configured_manager.cache_clear()


def _case_list_provider():
    """Select the read-only case-list transaction provider."""
    if os.environ.get("IMMIGRATION_PG_MANAGER_LIST_ENABLED") == "1":
        return manager_provider()
    return adapter()



def _case_document_read_provider():
    """Select manager-backed case/document reads only when enabled."""
    if os.environ.get("IMMIGRATION_PG_MANAGER_READS_ENABLED") == "1":
        return manager_provider()
    return adapter()


def _persist_manager_assessment(conn, case, assessment_id, snapshot):
    """Persist atomically; translate known database conflicts to HTTP 409."""
    try:
        conn.execute(
            """
            SELECT tenant_app.persist_manager_assessment(
                %s::uuid,
                %s::uuid,
                %s::integer,
                %s::jsonb,
                %s::jsonb,
                %s::jsonb
            )
            """,
            (
                str(case[0]),
                assessment_id,
                case[1],
                json.dumps(case[4]),
                json.dumps(case[5]),
                json.dumps(snapshot),
            ),
        ).fetchone()
    except Exception as exc:
        message = getattr(
            getattr(exc, "diag", None),
            "message_primary",
            None,
        )
        conflicts = {
            "Stale case version": "Stale version: refresh case before updating",
            "Assessment inputs are stale": "Assessment inputs changed: refresh case",
            "Consent is not active": "Consent is not active",
        }
        if getattr(exc, "sqlstate", None) == "P0001" and message in conflicts:
            raise HTTPException(409, conflicts[message]) from exc
        raise


def _assessment_write_provider():
    """Manager-backed assessment writes are independently opt-in."""
    if os.environ.get(
        "IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED"
    ) == "1":
        return manager_provider()
    return adapter()


def _assessment_read_provider():
    """Select manager-backed assessment reads only when enabled."""
    if os.environ.get("IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED") == "1":
        return manager_provider()
    return adapter()


def _tenant(identity):
    return validated_tenant_id(identity['tenant_id'])

def _row_view(row):
    return {'id':str(row[0]), 'version':row[1], 'created_at':row[2].isoformat(),
            'updated_at':row[3].isoformat(), 'profile':row[4], 'fsw':row[5]}

@router.post('/cases', status_code=201)
def create_case(body: CaseInput, identity=Depends(require_identity)):
    require_role(identity, 'admin', 'reviewer')
    require_consent(body.profile)
    tenant = _tenant(identity)
    case_id = str(uuid4())
    stamp = datetime.now(timezone.utc)
    with adapter().tenant_transaction(tenant) as conn:
        row = conn.execute('''INSERT INTO tenant_app.cases
            (tenant_id,id,applicant_id,profile_json,fsw_json,owner_id,version,created_at,updated_at)
            VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s,1,%s,%s)
            RETURNING id,version,created_at,updated_at,profile_json,fsw_json''',
            (tenant,case_id,body.profile.applicant_id,body.profile.model_dump_json(),
             body.fsw.model_dump_json(),identity['id'],stamp,stamp)).fetchone()
    return _row_view(row)

@router.get('/cases')
def list_cases(limit: int=Query(50,ge=1,le=100), offset: int=Query(0,ge=0), identity=Depends(require_identity)):
    with _case_list_provider().tenant_transaction(_tenant(identity)) as conn:
        rows = conn.execute('''SELECT id,applicant_id,version,created_at,updated_at
            FROM tenant_app.cases WHERE (%s = 'admin' OR owner_id=%s)
            ORDER BY created_at DESC,id LIMIT %s OFFSET %s''',
            (identity['role'],identity['id'],limit,offset)).fetchall()
    return {'items':[{'id':str(r[0]),'applicant_id':r[1],'version':r[2],
                      'created_at':r[3].isoformat(),'updated_at':r[4].isoformat()} for r in rows],
            'limit':limit,'offset':offset}

def _visible_case(conn,case_id,identity, lock=False):
    try:
        case_id = str(UUID(case_id))
    except (ValueError,TypeError):
        raise HTTPException(404,'Case not found')
    row = conn.execute('''SELECT id,version,created_at,updated_at,profile_json,fsw_json,owner_id,
        consent_withdrawn_at
        FROM tenant_app.cases WHERE id=%s AND (%s='admin' OR owner_id=%s)'''+(' FOR UPDATE' if lock else ''),
        (case_id,identity['role'],identity['id'])).fetchone()
    if row is None:
        raise HTTPException(404,'Case not found')
    return row


def _visible_case_for_read(conn, case_id, identity):
    """Authorize a read without requiring legacy write-path columns."""
    try:
        case_id = str(UUID(case_id))
    except (ValueError, TypeError):
        raise HTTPException(404, "Case not found")

    row = conn.execute(
        """
        SELECT id, version, created_at, updated_at,
               profile_json, fsw_json, owner_id
        FROM tenant_app.cases
        WHERE id = %s
          AND (%s = 'admin' OR owner_id = %s)
        """,
        (case_id, identity["role"], identity["id"]),
    ).fetchone()

    if row is None:
        raise HTTPException(404, "Case not found")

    return row



def _authorized_case_for_read(conn, case_id, identity):
    """Preserve legacy reads unless manager-backed reads are enabled."""
    if os.environ.get("IMMIGRATION_PG_MANAGER_READS_ENABLED") == "1":
        return _visible_case_for_read(conn, case_id, identity)
    return _visible_case(conn, case_id, identity)


def _require_active_postgres_consent(case):
    """Require active consent after locking and authorizing the case."""
    if case[7] is not None:
        raise HTTPException(
            409, 'Consent withdrawn: applicant processing is disabled'
        )
    profile = ApplicantProfile.model_validate(case[4])
    if not profile.consent_to_process:
        raise HTTPException(
            409, 'Active applicant consent is required for processing'
        )


@router.get('/cases/{case_id}')
def read_case(case_id: str,identity=Depends(require_identity)):
    with _case_document_read_provider().tenant_transaction(_tenant(identity)) as conn:
        return _row_view(_authorized_case_for_read(conn,case_id,identity))

@router.put('/cases/{case_id}')
def update_case(case_id: str,body: CaseUpdate,identity=Depends(require_identity)):
    require_role(identity,'admin','reviewer')
    require_consent(body.profile)
    with adapter().tenant_transaction(_tenant(identity)) as conn:
        old = _visible_case(conn,case_id,identity,lock=True)
        if identity['role'] != 'admin' and old[6] != identity['id']:
            raise HTTPException(403,'Only case owner can modify')
        if old[1] != body.expected_version:
            raise HTTPException(409,'Stale version: refresh case before updating')
        if old[7] is not None:
            raise HTTPException(409,'Consent withdrawn: ordinary updates are disabled')
        row = conn.execute('''UPDATE tenant_app.cases SET applicant_id=%s,profile_json=%s::jsonb,
            fsw_json=%s::jsonb,version=version+1,updated_at=%s WHERE id=%s
            RETURNING id,version,created_at,updated_at,profile_json,fsw_json''',
            (body.profile.applicant_id,body.profile.model_dump_json(),body.fsw.model_dump_json(),
             datetime.now(timezone.utc),old[0])).fetchone()
    return _row_view(row)



# Sprint 22F: explicit, versioned PostgreSQL consent withdrawal.

@router.post('/cases/{case_id}/consent/withdraw')
def withdraw_postgres_case_consent(
    case_id: str,
    body: ConsentWithdrawalRequest,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        case = _visible_case(conn, case_id, identity, lock=True)

        if identity['role'] != 'admin' and case[6] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')

        if case[1] != body.expected_version:
            raise HTTPException(409, 'Stale version: refresh case before updating')

        profile = ApplicantProfile.model_validate(case[4])

        if not profile.consent_to_process:
            raise HTTPException(409, 'Consent is not active')

        profile.consent_to_process = False
        timestamp = datetime.now(timezone.utc)

        conn.execute(
            "SELECT set_config('app.actor_id', %s, true)",
            (identity['id'],),
        )

        row = conn.execute(
            """
            UPDATE tenant_app.cases
            SET profile_json=%s::jsonb,
                consent_withdrawn_at=%s,
                consent_withdrawn_by=%s,
                version=version+1,
                updated_at=%s
            WHERE id=%s AND consent_withdrawn_at IS NULL
            RETURNING version
            """,
            (
                profile.model_dump_json(),
                timestamp,
                identity['id'],
                timestamp,
                case[0],
            ),
        ).fetchone()

        if row is None:
            raise HTTPException(409, 'Consent already withdrawn')

    return {
        'case_id': str(case[0]),
        'version': row[0],
        'consent_withdrawn_at': timestamp.isoformat(),
        'consent_withdrawn_by': identity['id'],
    }


# Sprint 15B: PostgreSQL assessment persistence

@router.post('/cases/{case_id}/assessments', status_code=201)
def create_postgres_assessment(
    case_id: str,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    manager_writes = (
        os.environ.get(
            "IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED"
        ) == "1"
    )

    with _assessment_write_provider().tenant_transaction(
        _tenant(identity)
    ) as conn:
        if manager_writes:
            case = _visible_case_for_read(conn, case_id, identity)
        else:
            case = _visible_case(conn, case_id, identity, lock=True)

        if identity['role'] != 'admin' and case[6] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')

        profile = ApplicantProfile.model_validate(case[4])
        fsw = FSWDetails.model_validate(case[5])

        require_consent(profile)

        result = assess_all(
            UnifiedRequest(profile=profile, fsw=fsw)
        )

        payload = result.model_dump(mode='json')
        payload['audit']['persistence'] = (
            'postgres_assessment_snapshot_stored'
        )

        for program in payload['programs'].values():
            program['audit']['persistence'] = (
                'embedded_in_postgres_assessment_snapshot'
            )

        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    'profile': profile.model_dump(mode='json'),
                    'fsw': fsw.model_dump(mode='json'),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()

        assessment_id = str(uuid4())
        timestamp = datetime.now(timezone.utc).isoformat()

        snapshot = {
            'created_at': timestamp,
            'case_version': case[1],
            'ruleset': result.ruleset,
            'input_sha256': fingerprint,
            'assessment': payload,
        }

        if manager_writes:
            _persist_manager_assessment(
                conn, case, assessment_id, snapshot
            )
        else:
            conn.execute(
                """
                INSERT INTO tenant_app.assessments
                    (tenant_id, id, case_id, result_json)
                VALUES (%s, %s, %s, %s::jsonb)
                """,
                (
                    _tenant(identity),
                    assessment_id,
                    str(case[0]),
                    json.dumps(snapshot),
                ),
            )

    return {
        'id': assessment_id,
        'case_id': str(case[0]),
        **snapshot,
    }


@router.get('/cases/{case_id}/assessments')
def list_postgres_assessments(
    case_id: str,
    identity=Depends(require_identity),
):
    manager_reads = (
        os.environ.get("IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED") == "1"
    )
    with _assessment_read_provider().tenant_transaction(_tenant(identity)) as conn:
        if manager_reads:
            case = _visible_case_for_read(conn, case_id, identity)
        else:
            case = _visible_case(conn, case_id, identity)

        profile = ApplicantProfile.model_validate(case[4])
        fsw = FSWDetails.model_validate(case[5])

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
            '''
            SELECT id, result_json
            FROM tenant_app.assessments
            WHERE case_id = %s
            ORDER BY (result_json->>'created_at') DESC, id DESC
            ''',
            (case[0],),
        ).fetchall()

    items = []

    for row in rows:
        snapshot = row[1]
        saved_fingerprint = snapshot.get('input_sha256')

        if not saved_fingerprint:
            freshness = 'unknown'
        elif saved_fingerprint == current_fingerprint:
            freshness = 'current'
        else:
            freshness = 'stale'

        items.append({
            'id': str(row[0]),
            'case_id': str(case[0]),
            **snapshot,
            'freshness': freshness,
            'current_case_version': case[1],
        })

    return {'items': items}

# Sprint 15C: PostgreSQL document metadata

def _document_view(row):
    return {
        'id': str(row[0]),
        'case_id': str(row[1]),
        'document_type': row[2],
        'title': row[3],
        'status': row[4],
        'reviewer_notes': row[5],
        'verified_at': row[6].isoformat() if row[6] else None,
        'created_at': row[7].isoformat(),
        'updated_at': row[8].isoformat(),
    }


def _document_columns():
    return """
        id, case_id, document_type, title, status,
        reviewer_notes, verified_at, created_at, updated_at
    """


@router.post('/cases/{case_id}/documents', status_code=201)
def create_postgres_document(
    case_id: str,
    body: DocumentInput,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')
    tenant = _tenant(identity)

    with adapter().tenant_transaction(tenant) as conn:
        case = _visible_case(conn, case_id, identity, lock=True)

        if identity['role'] != 'admin' and case[6] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')

        _require_active_postgres_consent(case)

        document_id = str(uuid4())
        timestamp = datetime.now(timezone.utc)
        verified = timestamp if body.status == 'verified' else None

        row = conn.execute(
            """
            INSERT INTO tenant_app.documents (
                tenant_id, id, case_id, document_type, title,
                status, reviewer_notes, verified_at,
                created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING
                id, case_id, document_type, title, status,
                reviewer_notes, verified_at, created_at, updated_at
            """,
            (
                tenant,
                document_id,
                str(case[0]),
                body.document_type,
                body.title,
                body.status,
                body.reviewer_notes,
                verified,
                timestamp,
                timestamp,
            ),
        ).fetchone()

    return _document_view(row)



@router.get('/cases/{case_id}/document-readiness')
def postgres_document_readiness(
    case_id: str,
    identity=Depends(require_identity),
):
    from .document_readiness import summarize_document_readiness

    with _case_document_read_provider().tenant_transaction(_tenant(identity)) as conn:
        case = _authorized_case_for_read(conn, case_id, identity)
        rows = conn.execute(
            'SELECT status FROM tenant_app.documents WHERE case_id = %s',
            (case[0],),
        ).fetchall()

    return {
        'case_id': str(case[0]),
        **summarize_document_readiness(
            [{'status': row[0]} for row in rows]
        ),
    }


@router.get('/cases/{case_id}/documents')
def list_postgres_documents(
    case_id: str,
    identity=Depends(require_identity),
):
    with _case_document_read_provider().tenant_transaction(_tenant(identity)) as conn:
        case = _authorized_case_for_read(conn, case_id, identity)

        rows = conn.execute(
            """
            SELECT
                id, case_id, document_type, title, status,
                reviewer_notes, verified_at, created_at, updated_at
            FROM tenant_app.documents
            WHERE case_id = %s
            ORDER BY created_at, id
            """,
            (case[0],),
        ).fetchall()

    return {'items': [_document_view(row) for row in rows]}


@router.put('/cases/{case_id}/documents/{document_id}')
def review_postgres_document(
    case_id: str,
    document_id: str,
    body: DocumentUpdate,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')
    tenant = _tenant(identity)

    try:
        document_id = str(UUID(document_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Document not found')

    with adapter().tenant_transaction(tenant) as conn:
        case = _visible_case(conn, case_id, identity, lock=True)

        if identity['role'] != 'admin' and case[6] != identity['id']:
            raise HTTPException(403, 'Only case owner can modify')

        _require_active_postgres_consent(case)

        old = conn.execute(
            """
            SELECT verified_at
            FROM tenant_app.documents
            WHERE id = %s AND case_id = %s
            FOR UPDATE
            """,
            (document_id, case[0]),
        ).fetchone()

        if old is None:
            raise HTTPException(404, 'Document not found')

        timestamp = datetime.now(timezone.utc)

        verified = (
            (old[0] or timestamp)
            if body.status == 'verified'
            else None
        )

        row = conn.execute(
            """
            UPDATE tenant_app.documents
            SET document_type = %s,
                title = %s,
                status = %s,
                reviewer_notes = %s,
                verified_at = %s,
                updated_at = %s
            WHERE id = %s AND case_id = %s
            RETURNING
                id, case_id, document_type, title, status,
                reviewer_notes, verified_at, created_at, updated_at
            """,
            (
                body.document_type,
                body.title,
                body.status,
                body.reviewer_notes,
                verified,
                timestamp,
                document_id,
                case[0],
            ),
        ).fetchone()

    return _document_view(row)


# Sprint 16A: authenticated explanation of stored assessment snapshots

@router.get('/cases/{case_id}/assessments/{assessment_id}/explanation')
def explain_postgres_assessment(
    case_id: str,
    assessment_id: str,
    identity=Depends(require_identity),
):
    from .ai_explanation import prepare_explanation
    from .unified import UnifiedAssessment

    try:
        assessment_uuid = str(UUID(assessment_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Assessment not found')

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        case = _visible_case(conn, case_id, identity)

        row = conn.execute(
            """
            SELECT result_json
            FROM tenant_app.assessments
            WHERE id = %s AND case_id = %s
            """,
            (assessment_uuid, case[0]),
        ).fetchone()

        if row is None:
            raise HTTPException(404, 'Assessment not found')

        snapshot = row[0]

        try:
            assessment = UnifiedAssessment.model_validate(
                snapshot['assessment']
            )
            case_version = snapshot['case_version']
            if not isinstance(case_version, int) or isinstance(case_version, bool):
                raise ValueError('Invalid case version')
            explanation = prepare_explanation(assessment)
        except (KeyError, TypeError, ValueError):
            raise HTTPException(
                500,
                'Stored assessment snapshot is invalid',
            ) from None

    from .ai_payload import build_safe_ai_payload
    from .ai_factory import get_ai_provider

    safe_payload = build_safe_ai_payload(explanation)
    from pydantic import ValidationError

    try:
        provider = get_ai_provider()
    except (ValidationError, RuntimeError):
        raise HTTPException(
            status_code=503,
            detail="AI explanation service unavailable",
        ) from None

    try:
        draft = provider.generate(safe_payload)
    except (RuntimeError, ValidationError):
        raise HTTPException(
            status_code=503,
            detail="AI explanation service unavailable",
        ) from None

    return {
        'assessment_id': assessment_uuid,
        'case_id': str(case[0]),
        'case_version': snapshot['case_version'],
        'explanation': explanation.model_dump(mode='json'),
        'draft': draft.model_dump(mode='json'),
    }


# Sprint 17B: professional review drafts

@router.post(
    '/cases/{case_id}/assessments/{assessment_id}/reviews',
    status_code=201,
)
def create_postgres_review(
    case_id: str,
    assessment_id: str,
    body: CreateReviewRequest,
    identity=Depends(require_identity),
):
    from .ai_explanation import prepare_explanation
    from .ai_payload import build_safe_ai_payload
    from .ai_safe_provider import LocalSafeProvider
    from .ai_config import load_ai_config
    from pydantic import ValidationError
    from .unified import UnifiedAssessment

    require_role(identity, 'admin', 'reviewer')

    # Reject unsupported provider configuration without running inference.
    try:
        load_ai_config()
    except (ValidationError, RuntimeError):
        raise HTTPException(
            503, 'AI explanation service unavailable'
        ) from None

    try:
        assessment_uuid = str(UUID(assessment_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Assessment not found') from None

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        conn.execute(
            "SELECT set_config('app.actor_id', %s, true)",
            (identity['id'],),
        )
        case = _visible_case(conn, case_id, identity, lock=True)
        _require_active_postgres_consent(case)

        row = conn.execute(
            """
            SELECT result_json
            FROM tenant_app.assessments
            WHERE id = %s AND case_id = %s
            """,
            (assessment_uuid, case[0]),
        ).fetchone()

        if row is None:
            raise HTTPException(404, 'Assessment not found')

        try:
            snapshot = row[0]
            assessment = UnifiedAssessment.model_validate(
                snapshot['assessment']
            )
            explanation = prepare_explanation(assessment)
            safe_payload = build_safe_ai_payload(explanation)
        except (KeyError, TypeError, ValueError):
            raise HTTPException(
                500, 'Stored assessment snapshot is invalid'
            ) from None

        # Keep review creation deterministic while holding the case lock.
        # Local Ollama is permitted only for read-only explanations.
        draft = LocalSafeProvider().generate(safe_payload)

        review_id = str(uuid4())

        frozen_explanation = {
            'explanation': explanation.model_dump(mode='json'),
            'draft': draft.model_dump(mode='json'),
        }

        conn.execute(
            """
            INSERT INTO tenant_app.assessment_reviews
                (tenant_id, id, assessment_id, status, explanation_json, reviewer_notes)
            VALUES (%s, %s, %s, 'draft', %s::jsonb, %s)
            """,
            (
                _tenant(identity),
                review_id,
                assessment_uuid,
                json.dumps(frozen_explanation),
                body.reviewer_notes,
            ),
        )


    return {
        'id': review_id,
        'case_id': str(case[0]),
        'assessment_id': assessment_uuid,
        'status': 'draft',
        'version': 1,
        'reviewer_notes': body.reviewer_notes,
        'explanation': frozen_explanation,
    }



# Sprint 20E: shared review queue joins and authorization filters

_REVIEW_QUEUE_FILTER_SQL = """
FROM tenant_app.assessment_reviews AS r
JOIN tenant_app.assessments AS a
  ON a.id = r.assessment_id
 AND a.tenant_id = r.tenant_id
JOIN tenant_app.cases AS c
  ON c.id = a.case_id
 AND c.tenant_id = a.tenant_id
WHERE r.status IN ('draft', 'in_review')
  AND (%s::text IS NULL OR r.status = %s)
  AND (%s = 'admin' OR c.owner_id = %s)
"""


def _review_queue(conn, identity, limit, offset, status):
    """Fetch the authorized, paginated professional review queue."""
    total = conn.execute(
        f"""
        SELECT COUNT(*)
{_REVIEW_QUEUE_FILTER_SQL}
        """,
        (status, status, identity['role'], identity['id']),
    ).fetchone()[0]

    rows = conn.execute(
        f"""
        SELECT r.id, c.id, a.id, r.status, r.version,
               r.reviewer_id, r.created_at, r.updated_at
{_REVIEW_QUEUE_FILTER_SQL}
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT %s OFFSET %s
        """,
        (status, status, identity['role'], identity['id'], limit, offset),
    ).fetchall()

    return {
        'items': _serialize_review_queue_items(rows),
        'total': total,
        'limit': limit,
        'offset': offset,
    }


def _review_summary(conn, identity):
    """Count pending reviews visible to the authorized professional."""
    row = conn.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE r.status = 'draft'),
            COUNT(*) FILTER (WHERE r.status = 'in_review')
{_REVIEW_QUEUE_FILTER_SQL}
        """,
        (None, None, identity['role'], identity['id']),
    ).fetchone()

    return {
        'total': row[0],
        'draft': row[1],
        'in_review': row[2],
    }


def _serialize_review_queue_items(rows):
    """Convert review queue database rows into API response items."""
    return [
        {
            'id': str(row[0]),
            'case_id': str(row[1]),
            'assessment_id': str(row[2]),
            'status': row[3],
            'version': row[4],
            'reviewer_id': row[5],
            'created_at': row[6].isoformat(),
            'updated_at': row[7].isoformat(),
        }
        for row in rows
    ]


# Sprint 20F: read-only professional review dashboard summary

@router.get('/reviews/summary')
def get_postgres_review_summary(
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        return _review_summary(conn, identity)


# Sprint 20G: combined professional review dashboard

@router.get('/reviews/dashboard')
def get_postgres_review_dashboard(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Literal['draft', 'in_review'] | None = Query(None),
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        summary = _review_summary(conn, identity)

        queue = _review_queue(conn, identity, limit, offset, status)

    return {
        'summary': summary,
        'queue': queue,
    }


# Sprint 20A: professional review queue

@router.get('/reviews/queue')
def list_postgres_review_queue(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Literal['draft', 'in_review'] | None = Query(None),
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        return _review_queue(conn, identity, limit, offset, status)


# Sprint 19A: read-only professional review listing

@router.get('/cases/{case_id}/assessments/{assessment_id}/reviews')
def list_postgres_reviews(
    case_id: str,
    assessment_id: str,
    identity=Depends(require_identity),
):
    require_role(identity, 'admin', 'reviewer')

    try:
        assessment_uuid = str(UUID(assessment_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Assessment not found') from None

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        case = _visible_case(conn, case_id, identity)

        assessment = conn.execute(
            """
            SELECT id FROM tenant_app.assessments
            WHERE id = %s AND case_id = %s
            """,
            (assessment_uuid, case[0]),
        ).fetchone()

        if assessment is None:
            raise HTTPException(404, 'Assessment not found')

        rows = conn.execute(
            """
            SELECT id, status, version, reviewer_id, reviewer_notes,
                   created_at, updated_at, reviewed_at
            FROM tenant_app.assessment_reviews
            WHERE assessment_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (assessment_uuid,),
        ).fetchall()

    return {
        'items': [
            {
                'id': str(row[0]),
                'case_id': str(case[0]),
                'assessment_id': assessment_uuid,
                'status': row[1],
                'version': row[2],
                'reviewer_id': row[3],
                'reviewer_notes': row[4],
                'created_at': row[5].isoformat(),
                'updated_at': row[6].isoformat(),
                'reviewed_at': row[7].isoformat() if row[7] else None,
            }
            for row in rows
        ]
    }


# Sprint 17C: authenticated professional review transitions

@router.post('/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/transition')
def transition_postgres_review(
    case_id: str,
    assessment_id: str,
    review_id: str,
    body: ReviewTransitionRequest,
    identity=Depends(require_identity),
):
    from .review_workflow import can_transition

    require_role(identity, 'admin', 'reviewer')

    try:
        assessment_uuid = str(UUID(assessment_id))
        review_uuid = str(UUID(review_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Review not found') from None

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        case = _visible_case(conn, case_id, identity, lock=True)
        _require_active_postgres_consent(case)

        conn.execute(
            "SELECT set_config('app.actor_id', %s, true)",
            (identity['id'],),
        )

        row = conn.execute(
            """
            SELECT r.status, r.version
            FROM tenant_app.assessment_reviews AS r
            JOIN tenant_app.assessments AS a
              ON a.tenant_id = r.tenant_id
             AND a.id = r.assessment_id
            WHERE r.id = %s
              AND r.assessment_id = %s
              AND a.case_id = %s
            FOR UPDATE OF r
            """,
            (review_uuid, assessment_uuid, case[0]),
        ).fetchone()

        if row is None:
            raise HTTPException(404, 'Review not found')

        current_status, current_version = row

        if current_version != body.expected_version:
            raise HTTPException(
                409, 'Stale review version: refresh before updating'
            )

        if not can_transition(current_status, body.status):
            raise HTTPException(409, 'Invalid review status transition')

        final = body.status in ('approved', 'rejected')

        updated = conn.execute(
            """
            UPDATE tenant_app.assessment_reviews
            SET status = %s,
                version = version + 1,
                reviewer_id = %s,
                reviewer_notes = %s,
                reviewed_at = CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
                updated_at = GREATEST(
                    clock_timestamp(),
                    updated_at + INTERVAL '1 microsecond'
                )
            WHERE id = %s
            RETURNING status, version, reviewer_id, reviewer_notes, reviewed_at
            """,
            (
                body.status,
                identity['id'] if final else None,
                body.reviewer_notes,
                final,
                review_uuid,
            ),
        ).fetchone()

    return {
        'id': review_uuid,
        'assessment_id': assessment_uuid,
        'case_id': str(case[0]),
        'status': updated[0],
        'version': updated[1],
        'reviewer_id': updated[2],
        'reviewer_notes': updated[3],
        'reviewed_at': updated[4].isoformat() if updated[4] else None,
    }


# Sprint 20M: tenant-scoped professional review audit history.

@router.get(
    '/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history'
)
def get_postgres_review_history(
    case_id: str,
    assessment_id: str,
    review_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    identity=Depends(require_identity),
):
    # Internal CSV export may request up to 1000 events.
    # Public HTTP requests remain constrained to 1-100 by FastAPI.
    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise HTTPException(422, 'Invalid audit-history limit')
    require_role(identity, 'admin', 'reviewer')

    if from_date and to_date and from_date > to_date:
        raise HTTPException(422, 'from_date must not exceed to_date')

    start_at = (
        datetime.combine(from_date, time.min, timezone.utc)
        if from_date else None
    )
    end_before = (
        datetime.combine(to_date + timedelta(days=1), time.min, timezone.utc)
        if to_date and to_date < date.max else None
    )

    try:
        assessment_uuid = str(UUID(assessment_id))
        review_uuid = str(UUID(review_id))
    except (ValueError, TypeError):
        raise HTTPException(404, 'Review not found') from None

    with adapter().tenant_transaction(_tenant(identity)) as conn:
        case = _visible_case(conn, case_id, identity)

        review = conn.execute(
            """
            SELECT r.id
            FROM tenant_app.assessment_reviews AS r
            JOIN tenant_app.assessments AS a
              ON a.tenant_id = r.tenant_id
             AND a.id = r.assessment_id
            WHERE r.id = %s
              AND r.assessment_id = %s
              AND a.case_id = %s
            """,
            (review_uuid, assessment_uuid, case[0]),
        ).fetchone()

        if review is None:
            raise HTTPException(404, 'Review not found')

        # Sprint 20R: apply identical UTC filters to count and page queries.
        conditions = [
            "tenant_id = %s",
            "review_id = %s",
        ]
        parameters = [_tenant(identity), review_uuid]

        if start_at is not None:
            conditions.append("created_at >= %s")
            parameters.append(start_at)

        if to_date is not None and to_date < date.max:
            conditions.append("created_at < %s")
            parameters.append(end_before)

        where_clause = " AND ".join(conditions)

        total = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM tenant_app.assessment_review_events
            WHERE {where_clause}
            """,
            parameters,
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT id, actor_id, from_status, to_status,
                   notes, created_at
            FROM tenant_app.assessment_review_events
            WHERE {where_clause}
            ORDER BY created_at ASC, id ASC
            LIMIT %s OFFSET %s
            """,
            [*parameters, limit + 1, offset],
        ).fetchall()

    has_more = len(rows) > limit
    rows = rows[:limit]

    return {
        'review_id': review_uuid,
        'case_id': str(case[0]),
        'assessment_id': assessment_uuid,
        'limit': limit,
        'offset': offset,
        'has_more': has_more,
        'total': total,
        'items': [
            {
                'id': str(row[0]),
                'actor_id': row[1],
                'from_status': row[2],
                'to_status': row[3],
                'notes': row[4],
                'created_at': row[5].isoformat(),
            }
            for row in rows
        ],
    }


# Sprint 20S: bounded, authorized review audit-history CSV export.

def _csv_safe(value):
    """Prefix potentially executable spreadsheet values."""
    if value is None:
        return ""

    import unicodedata

    text = str(value)

    # Ignore leading whitespace, control and formatting characters
    # when detecting spreadsheet formula prefixes.
    candidate = text.lstrip()

    while candidate and (
        candidate[0].isspace()
        or unicodedata.category(candidate[0]) in ("Cc", "Cf")
    ):
        candidate = candidate[1:]

    if candidate.startswith(("=", "+", "-", "@")):
        return "'" + text

    return text


@router.get(
    "/cases/{case_id}/assessments/{assessment_id}/reviews/"
    "{review_id}/history/export"
)
def export_postgres_review_history(
    case_id: str,
    assessment_id: str,
    review_id: str,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    identity=Depends(require_identity),
):
    export_limit = 1000

    history = get_postgres_review_history(
        case_id=case_id,
        assessment_id=assessment_id,
        review_id=review_id,
        limit=export_limit,
        offset=0,
        from_date=from_date,
        to_date=to_date,
        identity=identity,
    )

    if history["total"] > export_limit or history["has_more"]:
        raise HTTPException(
            status_code=413,
            detail="Audit history exceeds the CSV export limit of 1000 events",
        )

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    columns = [
        "id",
        "actor_id",
        "from_status",
        "to_status",
        "notes",
        "created_at",
    ]
    writer.writerow(columns)

    for event in history["items"]:
        writer.writerow([
            _csv_safe(event.get(column))
            for column in columns
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition":
                f'attachment; filename="review-history-{history["review_id"]}.csv"',
            "Cache-Control": "no-store",
        },
    )
