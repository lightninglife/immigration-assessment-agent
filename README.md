# Canadian Immigration Assessment Agent

An initial **FastAPI adaptive intake prototype** for licensed immigration professionals. This is **not** a legal eligibility or CRS calculation engine. It provides no immigration advice and stores no applicant information.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs to try the API.

## Run tests

```bash
pytest -q
```

## Example

```bash
curl -X POST http://127.0.0.1:8000/v1/intake/next \\
  -H 'Content-Type: application/json' \\
  -d '{"applicant_id":"synthetic-001","consent_to_process":true,"age":29,"education_country":"India"}'
```

The response contains missing questions and conditional ECA follow-up.

## Scope and safeguards

- **Synthetic data only** for this sprint; no authentication, persistence, or production privacy controls yet.
- Consent is represented by a Boolean solely to demonstrate an intake gate; a production system needs a consent record, purpose, version, timestamp, revocation, and lawful handling.
- Questionnaire is deliberately incomplete. Real assessments require more detailed language, work, family, admissibility, immigration-history, and program-specific fields.
- NOC values and language scores are not verified. The API does not determine eligibility or issue recommendations.
- Before real-client use: implement authorization and tenancy, encrypted storage, audit logs, privacy review, source/versioned rules, and licensed professional oversight.

## Next milestones

1. Refine applicant profile schema with an immigration professional.
2. Add authentication and tenant-aware persistence.
3. Add validated program-specific intake branching and official-source provenance.
4. Implement deterministic, versioned rules with golden-case tests.
5. Add LLM-assisted explanations behind professional review gates.

## Sprint 2: richer applicant intake

The original `POST /v1/intake/next` endpoint remains compatible with existing payloads.
New optional fields include `date_of_birth`, `dependants_count`, `education_credentials`,
`current_permit_expiry`, `immigration_history`, and `canadian_connections`.

For list fields, `*_status` distinguishes `unknown` (not yet answered), `none`
(explicitly confirmed no records), and `provided` (one or more records). Legacy
nonempty lists with default `unknown` are still accepted for compatibility.

**Caution:** This is an intake prototype, not an eligibility calculator or a
production consent/privacy system. Numeric language score bounds are only
basic input sanity checks, not official test validation or CLB/NCLC conversion.
Do not enter real client data. All eligibility decisions require up-to-date,
versioned official rules and qualified professional review.

Run tests from the project root:

```bash
python -m pytest -q
```


## Sprint 3 — Conservative CEC preliminary screen

`POST /v1/assessment/cec` accepts the existing ApplicantProfile and returns versioned findings.
The engine is deliberately conservative: it can screen **one fully documented Canadian job**
against the 12-month / 1,560-hour threshold (30 hours/week cap) and approved English
language-test thresholds. It does **not** combine multiple jobs, handle French test
conversion, resolve exemptions, establish admissibility, or make legal determinations.
An inconclusive case returns `insufficient_information` for professional review.
`potentially_eligible` is a preliminary screening result, **not a confirmation of eligibility**.

For an illustrative positive screen, a fictional applicant needs `consent_to_process: true`,
`intends_to_live_outside_quebec: true`, a dated qualifying work record with the additional
verification booleans, and valid IELTS General / CELPIP General / PTE Core results.

Ruleset: `CEC-screen-2026-12-17-v1`. Revalidate against official IRCC guidance before any
professional or production use. This is an intentionally limited prototype.

## Sprint 3.1 — Consolidated CEC accuracy update

This is **preliminary screening only**, not a legal determination. Run `python -m pytest -q` (42 tests).

- Multiple work records are combined by calendar day, capped at 30 total hours per week across overlapping jobs. Hours are pro-rated from weekly schedules, not actual timesheets; professional verification is necessary.
- Language minimum thresholds are evaluated separately for IELTS General, CELPIP General, PTE Core, TEF Canada and TCF Canada; no mixing skills from different tests. Tests must be less than two years old at assessment. For TEF, supply `tef_score_scale: "legacy_equivalence"` only when the four scores are confirmed to be the IRCC legacy-equivalence scores. Other TEF scores trigger review.
- NOC 2021 verification is **only a small reviewed subset** (`app/rules/noc.py`); unknown NOCs trigger `needs_review` rather than guessing a TEER from digits. This must be replaced by a complete licensed/official versioned NOC dataset before production.
- Assessment `audit` includes ruleset, evaluation time, criterion statuses, capped hours, per-job flags, language threshold checks, and a SHA-256 fingerprint of selected inputs. This audit is returned in the response, **not stored**. Do not treat a hash as anonymization of sensitive data.
- Multiple-TEER cases use the stricter CLB threshold as a conservative screen; review occupation-specific work hours before any negative immigration conclusion.
- Physician self-employment exceptions, special university compensation, full-time-student exceptions, exact NOC duties, documentary evidence, and admissibility still require qualified professional review. The endpoint must not be used to make final client decisions.

Official source references:
- https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/who-can-apply/canadian-experience-class.html
- https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/documents/language-test.html
- https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/find-national-occupation-code.html

## Sprint 4: Federal Skilled Worker (FSW) preliminary assessment

`POST /v1/assessment/fsw` accepts `{"profile": <ApplicantProfile>, "fsw": <FSWDetails>}`.
It returns minimum requirement findings, six selection factors, confirmed points,
maximum possible points and an auditable ruleset. The FSW **67/100 selection grid
is not the Express Entry CRS**. Unverified factor scores remain `null`; the
maximum possible is an uncertainty bound, not an estimated score.

Example minimal request:

```json
{"profile":{"applicant_id":"fictional","consent_to_process":true,"age":29,"intends_to_live_outside_quebec":true},"fsw":{}}
```

The new `fsw` evidence object includes reviewed primary occupation, continuous
work, education equivalence, official language benchmarks, job offer, adaptability
and proof of funds/exemption. The API does not independently authenticate
reviewed flags. Work continuity, NOC duties, ECA validity, second-language tests,
job offer, adaptability, settlement funds and admissibility require professional
review and official documentary verification. No real applicant information
should be entered until privacy and security controls are implemented.

Ruleset: `FSW-screen-2026-12-17-v1`. Official IRCC reference:
https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry/who-can-apply/federal-skilled-workers.html

Run `python -m pytest -q` (57 tests as packaged). This is a screening prototype,
not a production immigration determination or legal advice.

## Sprint 5: unified assessment

`POST /v1/assessment/all` accepts a single applicant profile, optional FSW-specific reviewed details, and optional `as_of` date. It returns both independent CEC and FSW screens, a consolidated list of unresolved/failed criteria and unreviewed FSW selection factors, program ruleset identifiers and a response-only audit summary.

Example request:

```json
{
  "profile": {"applicant_id": "fictional-001", "consent_to_process": true},
  "fsw": {},
  "as_of": "2026-12-17"
}
```

The unified endpoint **does not** introduce a new eligibility determination, calculate CRS, or recommend a particular pathway. A `potential_pathway_identified` status means at least one underlying preliminary engine returned `potentially_eligible`; it is not a guarantee of immigration eligibility or invitation. The evidence checklist contains both missing and failed checks; failed requirements cannot be resolved merely by supplying documents. No application data is persisted by the endpoint. Do not send real client information to a prototype without appropriate privacy and security controls.

## Sprint 6 — Local professional workspace

The workspace provides local SQLite persistence and an API under `/v1/workspace`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/workspace/cases` | Create case (requires consent) |
| GET | `/v1/workspace/cases` | List case summaries (paginated) |
| GET | `/v1/workspace/cases/{case_id}` | Retrieve case |
| PUT | `/v1/workspace/cases/{case_id}` | Update with `expected_version` |
| POST | `/v1/workspace/cases/{case_id}/assessments` | Run and save unified assessment |
| GET | `/v1/workspace/cases/{case_id}/assessments` | Assessment history |
| POST | `/v1/workspace/cases/{case_id}/evidence` | Create evidence item |
| GET | `/v1/workspace/cases/{case_id}/evidence` | List evidence |
| PUT | `/v1/workspace/cases/{case_id}/evidence/{evidence_id}` | Update evidence status |
| GET | `/v1/workspace/cases/{case_id}/audit` | Read audit events |

By default the database is `data/workspace.sqlite3` relative to the working directory. Override with `IMMIGRATION_DB_PATH=/path/to/local.sqlite3`. The database and local secrets are excluded by `.gitignore`. Do not commit the database.

Example case creation (Swagger `/docs`):

```json
{"profile":{"applicant_id":"fictional-001","consent_to_process":true},"fsw":{}}
```

Copy the returned `id` (case UUID) into subsequent routes. To run and save a new assessment, call `POST /v1/workspace/cases/{case_id}/assessments`. Use `GET .../assessments` for immutable result snapshots. The audit log stores event metadata but not full applicant profiles; assessment snapshots do contain applicant screening results.

**Security limitations:** Local development prototype only. There is no authentication, authorization, user/tenant separation, field-level encryption, retention/deletion policy, verified identity, document upload, or production audit security. Do not enter real client PII. Consent flag is only a prototype gate, not a complete privacy/compliance workflow. SQLite is local and not encrypted by the app. Prior assessment snapshots remain after case updates; production will require lawful erasure and retention policies. Do not expose the API publicly.

Run tests: `python -m pytest -q`.


## Sprint 7 — Document registry and PDF reports

Local prototype, no uploaded file bytes. New endpoints:
- `POST /v1/workspace/cases/{case_id}/documents`: register document metadata.
- `GET /v1/workspace/cases/{case_id}/documents`: list registered documents.
- `PUT /v1/workspace/cases/{case_id}/documents/{document_id}`: update review status and notes.
- `GET /v1/workspace/cases/{case_id}/document-checklist`: evidence needs from latest saved assessment, alongside registered document metadata. No automatic matching or verification.
- `GET /v1/workspace/cases/{case_id}/reports/latest.pdf`: download PDF from latest saved assessment.

`pip install -r requirements.txt` adds ReportLab for PDF generation. The PDF contains a pseudonymous applicant ID, ruleset, screening results, checklist and audit fingerprint; it excludes full profile data and reviewer notes. Report endpoints return 409 until an assessment exists. For real applicants, authentication, authorization, encryption, retention/deletion policies, access logging and independent rules verification are required.

## Sprint 8: authenticated workspace (local development)

**Breaking change:** All `/v1/workspace/*` endpoints require a bearer token. The `/v1/auth/login` endpoint accepts a username and password. The other screening endpoints remain stateless and unauthenticated: **do not submit real personal data to them on a public server**.

1. Back up your existing `data/workspace.sqlite3` outside Git before installing.
2. Start with an administrator (interactive password prompt; never commit passwords):
   `python -m app.security bootstrap-admin --username admin`
3. Run `python -m uvicorn app.main:app --reload --host 127.0.0.1`.
4. In `/docs`, call `POST /v1/auth/login` with your username and password. Copy the returned `access_token`, click **Authorize**, and paste the token in the HTTP bearer field. Swagger then sends `Authorization: Bearer <token>` automatically.
5. Admins can create additional users via `POST /v1/auth/users` with role `admin`, `reviewer`, or `viewer`. Reviewer accounts can create and update their own cases. Viewers may only read cases assigned to them. Admins can access all cases and assign case ownership with `PUT /v1/workspace/cases/{case_id}/owner` using a user ID.
6. Use `POST /v1/auth/logout` to revoke the current token. Tokens expire after eight hours.

Old cases are migrated in place by adding `owner_id` to the `cases` table. Existing cases have no owner initially and are visible only to administrators until assigned. Migration does not encrypt existing database content. This is **not** safe for real client PII without TLS, encrypted storage/backups, authentication rate limits, account lifecycle management, multi-tenant authorization review, retention/deletion controls, and a security assessment. Bind Uvicorn to loopback only. Protect the database file with operating-system permissions and keep it out of source control. Passwords are PBKDF2-HMAC-SHA256 with unique random salts; session tokens are stored as SHA-256 digests, not plaintext. The local test suite uses dependency overrides only in tests; the running application requires real authentication.


## Sprint 9 — Multi-user case access (local prototype)

New administrator-only endpoints:
- `GET /v1/auth/users` lists users without password material.
- `PATCH /v1/auth/users/{user_id}/active` enables or disables an account; disabling revokes all sessions. Cannot disable your own account or the final active administrator.
- `GET /v1/auth/security-events` shows security event metadata, not tokens or passwords.
- `PUT /v1/workspace/cases/{case_id}/owner` reassigns ownership to an active user.
- `POST /v1/workspace/cases/{case_id}/grants` with `{"user_id":"..."}` grants explicit **read-only** access to a case.
- `DELETE /v1/workspace/cases/{case_id}/grants/{user_id}` removes a grant.

A case grant allows reading case details, documents, evidence, assessments, checklist, and reports. It never grants write permission. Only an administrator or the case owner can modify a case. Nonexistent or inaccessible cases return 404. Existing database schema is migrated in place; back up the SQLite file before upgrading.

**Prototype warning:** Authentication is not sufficient for real client data. No tenant isolation, encryption at rest, MFA, login throttling, production-grade logging, immutable audit log, or secure deployment has been independently verified. Use fictional records only, bind Uvicorn to `127.0.0.1`, and do not expose Swagger publicly. Security event metadata is stored locally and is not tamper-proof.

## Sprint 10 — Production readiness foundations (still NOT production ready)

**Database schema version 10:** Existing SQLite databases are upgraded additively when the app connects. The new `login_attempts` table and `PRAGMA user_version=10` do not delete cases or users. Back up before installing. An unknown newer schema fails closed.

**Online-consistent backup** (SQLite backup API, including WAL data):

```bash
python -m app.operations status
python -m app.operations backup /mnt/d/ai_agent/backups/sprint10-before-upgrade.sqlite3
```

The backup command refuses to overwrite existing backups, verifies integrity and attempts to restrict file permissions. Keep backups outside the repo, encrypt them with a trusted OS/storage mechanism, and avoid real client data.

**Restore rehearsal** (stop Uvicorn first; never overwrite the active database):

```bash
IMMIGRATION_DB_PATH=/tmp/immigration-restore-rehearsal.sqlite3 python -m app.operations restore /mnt/d/ai_agent/backups/sprint10-before-upgrade.sqlite3 --confirm
IMMIGRATION_DB_PATH=/tmp/immigration-restore-rehearsal.sqlite3 python -m app.operations status
```

Use a unique restore path that does not already exist. Never run the restore command against an open/active database. The tool refuses to overwrite any existing database.

**Login throttling:** Five unsuccessful attempts per username in a rolling 15-minute window cause HTTP 429 and a `login_rate_limited` audit event. A successful login clears that username's failure history. This is not a substitute for network/IP rate limiting, MFA, account recovery, WAF, or monitoring.

**Deployment safety guard:** `IMMIGRATION_ENV` must be `development`; setting `production` deliberately prevents startup. All APIs, including the stateless assessment endpoints, remain unsuitable for public deployment or real client PII. Use `--host 127.0.0.1`, keep Swagger local, and do not set up internet exposure. Encryption at rest, MFA, audit integrity, data retention/deletion, TLS, tenant isolation, disaster recovery and independent security assessment remain open work.


## Sprint 11 — Secure deployment architecture (local prototype only)

**Never deploy this configuration to a public host or use real applicant data.** `IMMIGRATION_ENV=production` is intentionally blocked. Authentication, authorization and a Docker container do not make the application production-ready.

### Local Docker quick start (Docker Engine + Compose plugin required)

1. From the repository root, run `docker compose config` and `docker compose build`.
2. Run `docker compose up -d`. This uses a **new, separate named Docker volume**; it does not import or modify your WSL `data/workspace.sqlite3`.
3. Run `python scripts/verify_local_deployment.py` or visit `http://127.0.0.1:8001/docs`.
4. Bootstrap the **container-only** admin once: `docker compose exec -it immigration-agent python -m app.security bootstrap-admin --username admin`. Use a new unique password, not your WSL password.
5. Run `docker compose ps` and `docker compose logs --tail=30` to inspect health. Avoid logging passwords, tokens or applicant data.
6. Run `docker compose down` to stop. **Do not use `docker compose down -v`**, which deletes the container database volume.

Port 8001 is bound to loopback only. Stop any WSL Uvicorn process using 8001 before running Docker. Container uses non-root user, drops Linux capabilities, disallows privilege escalation, has a read-only root filesystem and a writable named SQLite volume. The application remains in development mode.

### AWS architecture — design only, do not deploy yet

Proposed future components: Route 53 -> CloudFront/WAF or ALB with TLS -> private ECS Fargate service -> managed PostgreSQL (RDS/Aurora) with encrypted storage, automated backups, IAM-based secrets retrieval, restricted security groups and per-tenant authorization. Centralized security monitoring and key rotation would be required. Current SQLite application does **not** support this architecture without a database layer redesign. Do not use a shared SQLite file across ECS tasks.

**Before real clients:** threat model, tenant isolation tests, encrypted storage and key lifecycle, MFA, TLS, database migration strategy, secrets management, privacy/data-retention controls, vulnerability scanning, secure CI/CD, restore drills, incident response and independent security review.

### Verification

`python -m pytest -q` runs the existing suite plus deployment configuration tests. No Docker daemon is required to run pytest. The Docker build and runtime health check must be validated separately on the developer's machine.


## Sprint 12 — experimental tenant isolation (fictional data only)

The existing SQLite workspace is assigned to the `legacy-default` tenant without deleting records. Existing accounts stay in that tenant. All new cases are assigned to the authenticated user's tenant; tenant administrators can only manage users and cases in their own tenant. Cross-tenant case lookup returns 404, and sharing/assignment to another tenant is rejected.

Provision a **second fictional tenant** offline (not via tenant administrator API):

```bash
python -m app.security create-tenant --tenant-name "Fictional Firm B" --username firm_b_admin
```

The CLI prompts for a password. Usernames are globally unique in this prototype. Back up the SQLite database before installing this sprint. Test on a **copy of your database first**, never with real applicant data. Do not run an older application image against a database after tenant schema migration; rebuild Docker after installing Sprint 12.

**Not production ready:** SQLite tenancy is application-enforced rather than PostgreSQL row-level security. Tenant-aware database constraints, audited migrations, audit scoping for anonymous login failures, cross-tenant concurrency tests, external security review, encryption, TLS, MFA, and tenant lifecycle tooling remain future work.


## Sprint 13 — PostgreSQL RLS laboratory (not application migration)

The main API still uses SQLite. This sprint adds an **independent**, local-only PostgreSQL 16 container on 127.0.0.1:5433 with tenant-scoped tables, composite foreign keys, and RLS. **Do not migrate real records or point the API at this database.** Use fictional data only.

Start the lab (choose a strong local-only password; do not commit or paste it):

```bash
read -rsp 'Sprint 13 local Postgres password: ' SPRINT13_POSTGRES_PASSWORD; echo
export SPRINT13_POSTGRES_PASSWORD
DOCKER_CONFIG="$HOME/.docker-sprint11" docker compose -f compose.postgres.yaml up -d
DOCKER_CONFIG="$HOME/.docker-sprint11" docker compose -f compose.postgres.yaml ps
```

Test RLS using the postgres bootstrap connection with `SET LOCAL ROLE app_runtime` (the verification script rolls back all test data):

```bash
docker compose -f compose.postgres.yaml exec -T postgres-rls \
  psql -U postgres -d immigration_rls_lab -v ON_ERROR_STOP=1 \
  < postgres/002_verify_rls.sql
python -m pytest -q
```

Expected SQL output ends in `PASS: PostgreSQL RLS denies unset tenant and isolates Firm A from Firm B`. The role `app_runtime` has no login and no BYPASSRLS. **Security caveat:** a production API must use a restricted database login, establish tenant context from server-verified identity inside each transaction (`SET LOCAL`), never accept a tenant ID from the client, and protect against arbitrary SQL execution and connection-pool context leaks. A tenant-settable session variable is not sufficient protection against SQL injection or a compromised runtime role. The lab is a database policy demonstration, not a secure production implementation.

Stop without destroying the volume:

```bash
docker compose -f compose.postgres.yaml down
```

**Do not use `down -v`** unless deliberately discarding this lab database. Next sprint should map the existing SQLite schema and implement controlled migration, application database adapter, transaction-scoped tenant context, and real PostgreSQL integration tests.

## Sprint 14A — PostgreSQL adapter laboratory

This is an **opt-in laboratory**, not a replacement for the SQLite workspace.
The API does not yet use PostgreSQL for case persistence. Never use real applicant
information or expose the PostgreSQL lab publicly.

Install dependencies: `python -m pip install -r requirements.txt`.
Start the Sprint 13 PostgreSQL lab as before. Set the lab connection URL locally
(do not commit it):

```bash
read -rsp 'Postgres lab password: ' PG_LAB_PASSWORD; echo
export SPRINT14_LAB_DATABASE_URL="postgresql://postgres:${PG_LAB_PASSWORD}@127.0.0.1:5433/immigration_rls_lab"
python -m scripts.verify_postgres_adapter
unset SPRINT14_LAB_DATABASE_URL PG_LAB_PASSWORD
python -m pytest -q
```

The lab uses `SET LOCAL ROLE app_runtime` because the Sprint 13 `app_runtime`
role is `NOLOGIN`. A production integration must instead use a dedicated
least-privileged LOGIN role, with no superuser privileges and no `BYPASSRLS`,
and must obtain tenant identity only from validated server-side authentication.
The `PostgresRLSAdapter` accepts a verified tenant UUID; it does not authenticate
users itself. The pool uses one connection in the lab to prove no context leakage
across sequential requests. Sprint 14B will integrate the full workspace schema.

## Sprint 14B — opt-in PostgreSQL case pilot

**Scope:** Fictional records only. The existing `/v1/workspace` SQLite API is unchanged.
The opt-in `/v1/postgres-pilot/cases` API supports create, list, read and optimistic
versioned update. Documents, assessments, sharing, audit events, and full backend
switching are **not** migrated yet. Do not use with real applicant data.

1. Apply `postgres/003_workspace_pilot.sql` to the running Sprint 13 PostgreSQL
   lab as `postgres`. It adds case fields and a restricted login role without
   disabling the existing RLS policies.
2. Set a strong password for `app_pilot_login` using interactive `psql`:
   `\\password app_pilot_login`. Do not put credentials into source control.
3. Set `IMMIGRATION_PG_PILOT_ENABLED=1` and
   `IMMIGRATION_PG_PILOT_DATABASE_URL` to a URL using `app_pilot_login`.
   Percent-encode special characters in the password. The URL is read only
   when a pilot endpoint is invoked.
4. Start Uvicorn on a spare loopback port (for example 8004). Authenticate
   using the existing SQLite-backed `/v1/auth/login` endpoint. The pilot
   routes use the verified identity's `tenant_id`, and the PostgreSQL adapter
   sets it with transaction-scoped `set_config(..., true)`.
5. Use only fictional profiles. Verify Firm A cannot list/read Firm B cases,
   and test updating a case with a stale `expected_version` returns 409.

**Security limitations:** This is a staged integration pilot, not a completed
production migration. The authentication and user store remain SQLite-backed;
PostgreSQL case owner IDs are text references to that store. The pilot currently
implements owner/admin access, not shared-case grants. The PostgreSQL login
role must remain restricted; never connect the pilot using `postgres` or a
role with BYPASSRLS. Further integration tests, transaction/session role
verification, deployment controls, and independent security review are required.

## Sprint 15 — PostgreSQL workspace expansion

The opt-in PostgreSQL pilot now supports authenticated case management,
saved unified assessments, assessment history, and document metadata.

- Assessment snapshots retain case version, ruleset, results, and audit fingerprint.
- Document metadata supports registration, listing, and review updates.
- PostgreSQL row-level security provides tenant-scoped access.
- Authentication remains SQLite-backed.
- Cross-tenant access and unauthorized modifications are tested.

The SQLite workspace remains available. This is not a complete production migration.

## Sprint 16 — Secure AI explanation foundation

The PostgreSQL assessment API now supports structured explanation drafts.

- **16A:** Structured explanations from deterministic CEC/FSW assessments.
- **16B:** Local mock explanation provider.
- **16C:** Privacy-bounded AI payloads with validated screening results and evidence counts.
- **16D:** Immutable provider configuration, controlled factory, and HTTP 503 error handling.

Endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/explanation`

External AI inference is disabled. The local provider makes no paid LLM calls.
Drafts require licensed professional review and are not legal advice.

## Sprint 17 — Professional review workflow

The opt-in PostgreSQL pilot supports authenticated professional review
workflows for assessment results.

- Create review drafts for saved assessments.
- Transition reviews through draft, in_review, approved, and rejected states.
- Enforce case ownership, tenant isolation, and optimistic version checks.
- Record review transitions in PostgreSQL audit events.

## Sprint 18 — Live PostgreSQL integration testing

Live HTTP integration tests verify review transitions, persisted database
state, audit history, stale-version rejection, and tenant isolation.

Tests use fictional records and a restricted PostgreSQL login.

## Sprint 19 — Secure assessment review listing

Endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews`

Authorized professionals can retrieve assessment review history.

- Enforces tenant isolation and case ownership.
- Rejects malformed or inaccessible resource identifiers.
- Returns review metadata without the full AI explanation payload.

## Sprint 20A — Professional review queue

Endpoint:

`GET /v1/postgres-pilot/reviews/queue?limit=50&offset=0`

The queue lists draft and in_review assessments requiring professional
attention across authorized cases.

- Reviewers see only cases they own.
- Administrators can access cases within their tenant.
- Approved reviews are excluded from the pending queue.
- Pagination uses validated limit and offset parameters.
- Applicant profiles and AI explanation payloads are excluded.

## Sprint 20B — Review queue security and pagination tests

Expanded live PostgreSQL HTTP integration coverage for the professional
review queue.

- Verify administrators can view pending reviews across case owners
  within the same tenant.
- Verify non-owner reviewers and other tenants cannot see those reviews.
- Verify viewer-role requests are rejected with HTTP 403.
- Verify pagination using limit and offset.
- Verify invalid pagination parameters return HTTP 422.
- Verify draft and in_review items remain in the pending queue.
- Verify approved reviews are excluded from the pending queue.

Tests use fictional records and the restricted PostgreSQL pilot login.
No production API or database schema changes were required.

## Sprint 20C — Review queue status filtering

Added optional status filtering to the PostgreSQL professional review queue.

- `GET /v1/postgres-pilot/reviews/queue` returns pending reviews.
- `?status=draft` returns draft reviews only.
- `?status=in_review` returns reviews currently in progress.
- Unsupported status values return HTTP 422.
- Existing `limit` and `offset` pagination remains available.
- Existing tenant isolation, role authorization, and case ownership
  restrictions remain enforced.
- Approved reviews remain excluded from the pending queue.

Live PostgreSQL HTTP integration tests cover valid and invalid filters,
including changes from draft to in_review.

No database schema migration or additional dependency was required.
All tests use fictional applicant data.

## Sprint 20D — Review queue pagination metadata

Added a `total` field to the PostgreSQL professional review queue.

The response now includes:

- `items`: reviews on the requested page.
- `total`: matching authorized reviews before pagination.
- `limit`: maximum number of items requested.
- `offset`: number of matching items skipped.

The total count respects tenant isolation, reviewer ownership,
administrator access, and optional status filtering.

A page may contain no items while `total` remains greater than zero
when the requested offset exceeds the number of matching reviews.

Live PostgreSQL HTTP tests verify counts for reviewers, administrators,
non-owners, other tenants, status filters, and pagination.

No database schema migration or new dependency was required.
Only fictional applicant data is used.

## Sprint 20E — Shared review queue filtering

Refactored the PostgreSQL professional review queue to reuse a single
SQL fragment for its count and paginated listing queries.

- Shared joins between reviews, assessments, and cases.
- Shared pending-review status filtering.
- Shared administrator and reviewer ownership restrictions.
- Existing PostgreSQL tenant isolation remains enforced.
- SQL parameters remain bound through `conn.execute()`.
- No changes to API response fields or pagination behavior.

The refactoring reduces the risk of count and listing queries
developing inconsistent authorization or filtering conditions.

No database migration or additional dependency was required.
All tests use fictional applicant data.

## Sprint 20F — Professional review dashboard summary

Added a read-only PostgreSQL endpoint for professional review dashboard
counts:

`GET /v1/postgres-pilot/reviews/summary`

The response contains:

- `total`: all pending reviews visible to the authorized professional.
- `draft`: pending reviews with draft status.
- `in_review`: pending reviews currently under review.

The endpoint reuses the shared review queue SQL filters introduced in
Sprint 20E, including tenant isolation and case ownership restrictions.

- Administrators can view counts across authorized cases in their tenant.
- Reviewers can view counts only for cases they own.
- Viewer-role requests are rejected with HTTP 403.
- Approved reviews are excluded from pending counts.
- No applicant profiles or explanation payloads are returned.

Live PostgreSQL HTTP tests verify role restrictions, tenant isolation,
ownership restrictions, and review status transitions.

No database migration or additional dependency was required.
All tests use fictional applicant data.

## Sprint 20G — Combined professional review dashboard

Added a read-only PostgreSQL endpoint combining review summary counts
and a paginated professional review queue:

`GET /v1/postgres-pilot/reviews/dashboard`

The response contains:

- `summary`: `total`, `draft`, and `in_review` counts.
- `queue`: `items`, `total`, `limit`, and `offset`.
- Optional `status` filter: `draft` or `in_review`.
- Pagination: `limit` defaults to 50 (range 1–100);
  `offset` defaults to 0 (minimum 0).

Summary counts remain unfiltered when a queue status filter is supplied.
The queue uses descending creation time and review ID ordering.

The dashboard reuses shared summary, queue, serialization, and SQL
filtering helpers with the existing standalone endpoints.

- Administrators can access reviews within their authorized tenant.
- Reviewers can access reviews for cases they own.
- Viewer-role requests are rejected with HTTP 403.
- Tenant isolation remains enforced through PostgreSQL RLS.
- Summary and queue queries execute within one tenant-scoped transaction.
- Invalid pagination or status parameters return HTTP 422.
- No applicant profiles or explanation payloads are returned.

Live PostgreSQL HTTP tests verify authorization, tenant isolation,
ownership restrictions, pagination, filtering, and response consistency.
The standard regression suite passes with 236 tests and 2 skips.

No database migration or additional dependency was required.
All tests use fictional applicant data.

## Sprint 20H — Multi-review dashboard integration tests

Expanded live PostgreSQL HTTP integration coverage for the professional review dashboard, including scenarios involving multiple reviews.

- Added 275 lines of integration tests.
- No application code or database migration changes.
- Uses fictional test data.

## Sprint 20I — Multi-case reviewer isolation

Expanded live PostgreSQL HTTP integration tests to verify reviewer isolation across multiple cases.

- Added 290 lines of integration tests.
- Focused on case ownership and reviewer access boundaries.
- No application code or database migration changes.

## Sprint 20J — Two-tenant review isolation

Expanded live PostgreSQL HTTP integration tests for review isolation across two populated tenants.

- Added 174 lines of integration tests.
- Strengthened verification of PostgreSQL tenant isolation.
- No application code or database migration changes.

## Sprint 20K — Cross-tenant review integrity

Added live PostgreSQL integration assertions verifying that denied cross-tenant review operations do not modify review state or audit history.

- Added 19 lines of integration tests.
- Strengthened review workflow integrity coverage.
- No application code or database migration changes.

## Sprint 20L — Invalid review transition integrity

Added live PostgreSQL integration assertions for invalid review status transitions.

- Verified that an approved review cannot transition backward to `in_review`.
- Verified HTTP 409 responses and preservation of review state, version, reviewer notes, and audit-event count.
- Added 33 lines of integration tests.
- No application code or database migration changes.

## Sprint 20M — Tenant-scoped review audit history API

Added a read-only PostgreSQL endpoint for professional review audit history:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history`

The endpoint returns review, case, and assessment identifiers, plus chronological audit events containing:

- Event ID and actor ID.
- Previous and new review statuses.
- Audit notes and creation timestamp.

Security and integrity safeguards:

- Requires an authenticated administrator or reviewer.
- Enforces case ownership for reviewers.
- Uses PostgreSQL Row-Level Security and an explicit tenant filter.
- Returns HTTP 404 for inaccessible cases or reviews.
- Does not modify review state or audit history.

Live PostgreSQL HTTP tests verify authorized retrieval, event ordering, actor attribution, same-tenant non-owner denial, and cross-tenant denial.

No database migration or additional dependency was required.

## Sprint 20N — Review audit-history security hardening

Expanded live PostgreSQL HTTP integration tests for the review audit-history API introduced in Sprint 20M.

Security coverage includes:

- Malformed case, assessment, and review UUIDs return HTTP 404.
- Valid but unrelated assessment and review UUIDs return HTTP 404.
- Viewer-role requests return HTTP 403, including when the user owns the case.
- Existing authorized reviewer, case-ownership, and cross-tenant isolation tests remain passing.

No application code, database migration, or additional dependency was required. All tests use fictional data.

## Sprint 20O — Review audit-history pagination

Added database-level pagination to the tenant-scoped review audit-history API introduced in Sprint 20M.

Endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history`

Pagination parameters:

- `limit`: Optional integer, default 50, allowed range 1–100.
- `offset`: Optional nonnegative integer, default 0.
- Invalid pagination parameters return HTTP 422.

Responses retain `review_id`, `case_id`, `assessment_id`, and `items`, and now include `limit`, `offset`, and `has_more`.

Events remain ordered by `created_at ASC, id ASC`. PostgreSQL uses parameterized `LIMIT` and `OFFSET` with one extra row to determine `has_more`. Only the requested number of events is returned.

Existing clients can omit pagination parameters, but responses are now capped at 50 events by default. Clients requiring additional events must request subsequent pages.

Live PostgreSQL HTTP tests cover multiple pages, ordering, pagination boundaries, empty pages, and invalid parameters. Existing authorization, case-ownership, and tenant-isolation protections remain in place.

No database migration or additional dependency was required. Fictional test data only.

## Sprint 20P — Audit-history pagination security hardening

Extended live PostgreSQL HTTP integration tests to verify that pagination cannot bypass existing review audit-history security controls.

Security coverage includes:

- Same-tenant non-owner reviewers receive HTTP 404.
- Cross-tenant reviewers receive HTTP 404.
- Viewer-role users receive HTTP 403.
- Each security boundary is tested with `limit=100` and offsets of `0` and `10000`.
- Unauthorized requests remain denied regardless of the requested pagination window.

Validation:

- Standard regression suite: **236 passed, 5 skipped, 1 warning**.
- Live PostgreSQL integration suite: **5 passed, 5 warnings**.

No application code, database migration, or additional dependency was required. All test data is fictional.

## Sprint 20Q — Review audit-history total count

Added a `total` field to the tenant-scoped review audit-history API.

Endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history`

The response now includes:

- `total`: Total number of audit events for the authorized review, independent of pagination.
- `limit`: Maximum number of events requested.
- `offset`: Number of events skipped.
- `has_more`: Whether additional events remain after the current page.
- `items`: Events returned for the requested page.

The total is calculated using a parameterized PostgreSQL `COUNT(*)` query filtered by `tenant_id` and `review_id`, within the existing tenant-scoped transaction and after authorization checks.

Existing pagination behavior and security controls remain unchanged.

Live PostgreSQL tests verify that `total` remains consistent across default requests, multiple pages, and empty pages.

Validation:

- Standard regression: **236 passed, 5 skipped, 1 warning**.
- Live PostgreSQL integration: **5 passed, 5 warnings**.

No database migration or additional dependency was required. Fictional test data only.

## Sprint 20R — Review audit-history UTC date filtering

Extended the tenant-scoped review audit-history endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history`

Optional query parameters:

- `from_date`: Inclusive UTC calendar date in `YYYY-MM-DD` format.
- `to_date`: Inclusive UTC calendar date in `YYYY-MM-DD` format.
- `limit`: Page size, from 1 to 100 (default 50).
- `offset`: Number of matching events to skip (default 0).

Date filtering uses UTC midnight boundaries: `created_at >= from_date`
and `created_at < the day after to_date`. The maximum supported date,
`9999-12-31`, has no upper timestamp bound.

Both the paginated event query and `total` count use identical date
filters. The `total` field therefore counts all matching events,
independently of pagination.

Malformed dates and reversed date ranges return HTTP 422. Existing
tenant isolation, case ownership, review association, and role-based
authorization remain enforced before audit events are retrieved.

Validation:

- Standard regression: **237 passed, 5 skipped, 1 warning**.
- Live PostgreSQL integration: **5 passed, 5 warnings**.
- Additional unit test verifies UTC midnight query boundaries.

No database migration or additional dependency was required.
Fictional test data only.

## Sprint 20S — Authorized review audit-history CSV export

Added a read-only CSV export endpoint:

`GET /v1/postgres-pilot/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/history/export`

The endpoint provides:

- A downloadable CSV attachment containing audit events in chronological order.
- Columns: `id`, `actor_id`, `from_status`, `to_status`, `notes`, and `created_at`.
- Optional `from_date` and `to_date` filters using inclusive UTC calendar dates (`YYYY-MM-DD`).
- The same tenant isolation, case ownership, review association, and role restrictions as JSON audit history.
- HTTP 403 for unauthorized viewer roles and HTTP 404 for inaccessible reviews.
- A maximum of 1,000 matching events per export; larger histories return HTTP 413 instead of a partial CSV.
- Spreadsheet formula-injection protection for exported values.
- A validated review UUID in the download filename and `Cache-Control: no-store`.

The public JSON history endpoint retains its separate pagination limit
of 1–100 events per request.

Validation:

- Standard regression: **249 passed, 5 skipped, 1 warning**.
- CSV security unit tests: **12 passed**.
- Targeted live PostgreSQL integration: **1 passed, 4 deselected, 2 warnings**.
- Full live PostgreSQL integration: **5 passed, 5 warnings**.

No database migration or additional dependency was required.
Fictional test data only.

## Sprint 20T — Final security and regression hardening

Strengthened the authorized review audit-history CSV export introduced
in Sprint 20S.

Security improvements:

- Expanded spreadsheet formula-injection detection to recognize
  leading Unicode control and formatting characters, including null,
  escape, byte-order-mark, and zero-width-space characters.
- Preserved original exported text while prefixing potentially
  executable spreadsheet values with an apostrophe.
- Added regression tests for export boundaries at 999, 1,000, and
  1,001 events, including the `has_more` safeguard.
- Verified CSV serialization of exactly 1,000 fictional audit events,
  including preservation of the first and last records.
- Retained the existing authorization checks, UTC date filtering,
  and public JSON pagination restrictions.

Validation:

- Standard regression: **259 passed, 5 skipped, 1 warning**.
- CSV unit tests: **22 passed**.
- Full live PostgreSQL integration: **5 passed, 5 warnings**.
- `git diff --check`: passed.

The export-boundary and 1,000-row serialization tests use mocked
history responses; live PostgreSQL tests exercise the existing
authorization and integration paths.

No database migration or additional dependency was required.
Fictional test data only.

## Sprint 21A — Authentication transaction hardening

Strengthened the local SQLite authentication prototype by explicitly
starting a `BEGIN IMMEDIATE` transaction before checking failed-login
attempt counts.

Security and regression coverage:

- Made serialization of login throttling checks and attempt updates
  explicit rather than relying on the preceding cleanup `DELETE`.
- Added a six-request concurrent failed-login regression test.
- Verified the expected threshold behavior: five HTTP 401 responses
  followed by one HTTP 429 response.
- Repeated the concurrency test 20 times successfully.
- Retained existing password hashing, session handling, role-based
  authorization, and tenant-scoping behavior.

Validation:

- Targeted authentication tests: **19 passed, 1 warning**.
- Standard regression: **260 passed, 5 skipped, 1 warning**.
- `git diff --check`: passed.

The warning concerns an existing Starlette/httpx deprecation.
No database migration or additional dependency was required.

This is local-prototype hardening only. SQLite throttling does not
replace production-grade authentication, network-level rate limiting,
TLS, security monitoring, or professional security review.
Fictional test data only.

## Current development status

- Completed and merged: Sprints 1–19, 20A–20T, 21A–21K, and 22A.
- Latest merged sprint: **22A — Professional pilot requirements**.
- Latest merged pull request: **#47**.
- Main branch baseline before Sprint 22B: `1579896`.
- Current development: **Sprint 22B — Professional onboarding and workspace workflow**.
- Latest full regression baseline: **323 passed, 5 skipped, 1 warning**.
- Environment: Local development, fictional applicant data only.

**Not production-ready.** Real applicant information must not be used
until security, privacy, compliance, operational, and professional
oversight requirements are satisfied.

Professional pilot requirements and acceptance criteria:
[docs/professional-pilot-requirements.md](docs/professional-pilot-requirements.md).

Run standard tests with `python -m pytest -q`.
Live PostgreSQL tests require explicitly enabled pilot configuration
and restricted database credentials.

## Sprint 22B — Professional onboarding audit safeguards

Sprint 22B strengthens the existing authenticated, tenant-scoped
professional onboarding workflow without introducing public
self-registration or external identity services.

Changes:

- Administrator-created users now generate a `user_created` security
  event with the authenticated administrator's ID as `actor_id`.
- Events identify the newly created user and assigned role without
  recording passwords.
- User insertion and audit insertion share a SQLite transaction;
  an audit failure rolls back user creation.
- Offline tenant provisioning and initial administrator bootstrap
  remain supported without falsely attributing actions to an
  authenticated API administrator.

New regression coverage in `tests/test_sprint22b_onboarding.py`:

- Administrator attribution for successful account creation.
- Tenant isolation of onboarding audit events.
- Transaction rollback when audit logging fails.

Validation: **323 passed, 5 skipped, 1 pre-existing
Starlette/httpx deprecation warning**.

This remains a local development prototype using fictional data.
Professional verification, privacy and security review, and
production operational safeguards are still required before
handling real applicant information.


## Sprint 21B — Assessment freshness tracking

Assessment history now reports input freshness for both SQLite
and the opt-in PostgreSQL pilot.

Each assessment-history item includes:

- `freshness`: `current`, `stale`, or `unknown`.
- `current_case_version`: the case version at history retrieval.

Freshness compares the stored assessment's `input_sha256` against
a SHA-256 fingerprint of the case's current, normalized applicant
profile and FSW details.

- `current`: the stored and current input fingerprints match.
- `stale`: the fingerprints differ.
- `unknown`: the historical snapshot has no input fingerprint.

A case version change alone does not make an assessment stale.
Restoring the original assessment inputs can return its freshness
to `current`. Historical assessment results remain unchanged.

Freshness describes **input consistency only**. It does not
establish immigration eligibility, verify supporting evidence,
or guarantee that the assessment uses the latest immigration
rules or policies. A licensed professional must review results.

PostgreSQL assessment history retains tenant-scoped access
controls. The PostgreSQL backend remains an opt-in pilot.

Validation: 262 passed, 5 skipped, 1 existing deprecation
warning in the full pytest suite.


## Sprint 21C — Assessment reliability and rollback safeguards

Added three failure-injection regression tests to verify that
unsuccessful assessment operations do not leave misleading
success records or partially persisted assessment snapshots.

Coverage:

- **SQLite audit failure:** Simulated an exception while recording
  `assessment_created`, after inserting the assessment snapshot.
  Verified that the snapshot was rolled back and no false success
  audit event remained.
- **PostgreSQL post-insert failure:** Simulated an exception after
  the assessment INSERT but before transaction completion.
  Verified that the fake transaction adapter rolled back the
  inserted snapshot and cleared its tenant context.
- **Assessment-engine failure:** Simulated an exception during
  assessment execution. Verified that no snapshot or false
  success audit event was created.

Validation:

- Sprint 21C targeted tests: **3 passed, 1 warning**.
- Full regression suite: **265 passed, 5 skipped, 1 warning**.
- No production-code changes or new dependencies required.

The PostgreSQL rollback test uses a simulated transaction adapter,
not a live PostgreSQL database. It does not independently prove
database-level rollback behavior in a deployed environment.

The warning is an existing Starlette/httpx deprecation.
All tests use fictional applicant data.

These safeguards establish regression coverage for the tested
failure scenarios, not comprehensive assessment correctness or
production readiness.

## Sprint 21D — Privacy and data lifecycle (SQLite prototype)

Added an administrator-only case deletion endpoint for the local
SQLite workspace:

`DELETE /v1/workspace/cases/{case_id}?confirm=DELETE`

The endpoint requires a valid bearer token with the `admin` role
and the exact confirmation value `DELETE`.

Security and lifecycle behavior:

- Tenant isolation is enforced before deletion. A case belonging
  to another tenant returns HTTP 404.
- Reviewers cannot delete cases, including cases they own.
- Missing or incorrect confirmation returns HTTP 422.
- A successful deletion removes the case and its related
  assessment snapshots, evidence, document metadata, case
  activity events, and case access grants.
- Related-record deletion and the `case_deleted` security event
  occur in one SQLite transaction. Audit failure rolls back
  the deletion.
- `BEGIN IMMEDIATE` serializes SQLite writers before the case
  existence and tenant checks.
- The retained security event contains the actor and case
  identifier, not the applicant profile or document contents.
- Repeating a successfully completed deletion returns HTTP 404.

This endpoint permanently removes the selected case from the
**active SQLite database**. The application does not provide
an undo operation. Operators should verify the case identifier
and tenant before issuing a confirmed deletion.

**Privacy limitations:** Deletion does not erase existing SQLite
backups, restored database copies, exported PDFs, downloaded
reports, external logs, or underlying storage remnants.
The security event intentionally retains the deleted case ID
and actor ID. No automated retention schedule, backup-expiry
workflow, secure-erasure guarantee, or legal-hold process
has been implemented.

The opt-in PostgreSQL pilot does **not** gain case deletion
from this change. Its related review and audit tables require
a separately designed, tenant-safe deletion workflow.

Validation:

- Sprint 21D targeted tests: **7 passed, 1 existing warning**.
- Full regression after initial implementation: **270 passed,
  5 skipped, 1 existing warning**.
- No database migration or new dependency required.

This is local-prototype lifecycle functionality, not a
production privacy-compliance certification. Use fictional
applicant records only.

## Sprint 21E — Read-only retention reporting

Offline SQLite report for fictional applicant cases.

Usage: `python -m app.operations retention-report --days 365`

Uses UTC-normalized `updated_at` timestamps and includes cases exactly at the cutoff. Invalid thresholds and timestamps are rejected.

Security limitations: read-only; database-wide across tenants; authorized offline operators only. Case IDs and timestamps are sensitive metadata. No applicant profiles are returned. No deletion, retention enforcement, backup cleanup, or PostgreSQL support. Prototype only; fictional data only.

Nine Sprint 21E regression tests cover reporting, timestamps, read-only behavior, CLI output, and error handling.


### Sprint 21F — Tenant-aware retention preview

The authenticated SQLite workspace provides an administrator-only,
read-only retention preview:

`GET /v1/workspace/retention-preview?days=365`

- Requires a valid bearer token and the `admin` role.
- Filters cases by the authenticated administrator's `tenant_id`
  directly in the SQLite query.
- Identifies candidates whose `updated_at` timestamp is at least
  the configured number of days old.
- Accepts integer thresholds from 1 through 36500 days.
- Normalizes timezone-aware timestamps to UTC.
- Returns `threshold_days`, `as_of`, `cutoff`, `candidate_count`,
  and `candidates` containing only `case_id` and `updated_at`.
- Rejects malformed or timezone-naive case timestamps.
- Does not return applicant profiles, assessments, or evidence.
- Does not modify cases, delete records, or enforce retention.

This endpoint is a review aid for authorized tenant administrators,
not an automated retention or deletion policy. Case identifiers and
timestamps remain sensitive metadata. The preview is calculated at
request time and can become outdated if cases change afterward.

The earlier offline `python -m app.operations retention-report`
command remains a separate, database-wide operator tool.

**Limitations:** SQLite prototype only; no PostgreSQL retention
preview, automatic deletion, backup cleanup, approval workflow,
or production-grade privacy/compliance guarantee. Use fictional
applicant data only.

Sprint 21F regression tests are in
`tests/test_sprint21f_retention_preview.py`.

### Sprint 21G — Retention preview pagination

The authenticated SQLite retention-preview endpoint supports
deterministic pagination:

`GET /v1/workspace/retention-preview?days=365&limit=50&offset=0`

- `days` is required and accepts values from 1 through 36500.
- `limit` defaults to 50 and accepts values from 1 through 100.
- `offset` defaults to 0 and must be nonnegative.
- Candidates are ordered by UTC-normalized `updated_at` ascending,
  then by `case_id` ascending to break timestamp ties.
- `candidate_count` reports all qualifying cases for the
  authenticated tenant before pagination.
- `candidates` contains only the requested page.
- An offset beyond the total returns an empty candidate list.
- Existing administrator-only authorization and SQL-level tenant
  isolation remain enforced.
- The endpoint is read-only and returns no applicant profiles.

**Limitations:** Offset pagination is calculated independently
for each request. If cases are added, updated, or deleted between
requests, page contents may shift. The implementation currently
collects and sorts all qualifying cases in memory before slicing;
pagination limits response size, not database scanning or memory use.

This is a SQLite prototype feature, not automated retention
enforcement. PostgreSQL support and backup cleanup are outside
this sprint. Use fictional applicant data only.

Sprint 21G tests:
`tests/test_sprint21g_retention_pagination.py`.

### Sprint 21H — SQLite retention-preview query scaling

Sprint 21H improves the authenticated, admin-only SQLite retention
preview endpoint introduced in Sprints 21F and 21G.

Implementation:

- SQLite performs retention candidate filtering and counting.
- SQLite orders candidates by normalized UTC timestamp and case ID.
- SQLite applies LIMIT and OFFSET before returning candidate rows.
- Python no longer builds and sorts an in-memory list containing
  every qualifying retention candidate.
- A SQLite user-defined function validates and normalizes timestamps
  using Python datetime parsing.
- All timestamps belonging to the authenticated tenant are validated
  before returning a page.
- Malformed or timezone-naive timestamps continue to produce HTTP 500.
- Tenant isolation, admin authorization, response fields, and
  read-only behavior remain unchanged.
- Regression tests cover UTC ordering, malformed timestamps outside
  the requested page, and SQL-side pagination.

Scalability limitations:

- The existing tenant_id index is used for tenant filtering.
- Timestamp validation and candidate counting still require scans
  of the tenant's cases.
- Normalized timestamps are calculated at query time rather than
  stored in an indexed UTC column.
- SQLite may use a temporary B-tree for chronological ordering.
- LIMIT/OFFSET reduces returned rows but does not guarantee
  constant-time pagination or eliminate temporary sorting.
- The current implementation performs separate validation, count,
  and page queries; it is not a single-snapshot reporting operation.
- This is a prototype optimization, not a production-scale
  retention engine or automatic deletion feature.

No retention records are deleted or modified by this endpoint.
The feature remains intended for fictional test data only.

### Sprint 21I — Consistent SQLite retention-preview snapshots

The administrator-only, tenant-scoped SQLite retention-preview endpoint
now explicitly starts a `BEGIN DEFERRED` transaction before validating
timestamps, counting candidates, and retrieving the requested page.

This ensures that all three queries observe a consistent SQLite read
snapshot, even when another connection updates cases during the request.

Safeguards and verification:

- The endpoint remains read-only; no cases are deleted or modified.
- Existing tenant isolation, role checks, UTC timestamp validation,
  ordering, and pagination behavior remain unchanged.
- A deferred transaction avoids acquiring a reserved writer lock.
- A deterministic concurrency test verifies that a writer can commit
  while the reader retains its original snapshot under SQLite WAL mode.
- Invalid timestamps continue returning HTTP 500 without exposing
  applicant information, and the connection manager rolls back on errors.
- The shared database connection manager and production journal-mode
  configuration are unchanged.

Limitations:

- SQLite rollback-journal deployments may delay concurrent writers
  while a read transaction remains active.
- Tenant-wide timestamp validation and counting still require scanning
  relevant rows; UTC normalization and ordering are not fully indexed.
- This endpoint is a retention preview, not an automated deletion or
  retention-enforcement mechanism.
- The application remains a prototype and is not approved for
  production processing of real applicant information.

### Sprint 21J — Retention-preview access auditing

The authenticated SQLite workspace now records a minimal security audit
event after each successful administrator retention-preview calculation.

- Endpoint: `GET /v1/workspace/retention-preview?days=365`.
- Event type: `retention_preview_accessed`.
- The event records the authenticated administrator ID and only the
  requested `days`, `limit`, `offset`, and total `candidate_count`.
- Audit details do not include applicant profiles, document contents,
  applicant identifiers, or candidate case identifiers.
- The existing tenant-scoped administrator security-event endpoint
  exposes events only for actors belonging to the requesting tenant.
- Unauthorized or invalid requests do not create successful-preview
  audit events.
- Audit writes occur in a separate transaction after the consistent
  SQLite read snapshot completes.
- If audit persistence fails, the request does not return a successful
  retention preview.
- Retention preview does not modify or delete applicant cases.
- This feature does not introduce automatic deletion, retention
  enforcement, background processing, or backup cleanup.

This remains a local authenticated prototype using fictional test data,
not a production-ready immigration case-management service.

### Sprint 21K — Retention security and readiness review

Sprint 21K validates the existing SQLite retention functionality through
cross-feature integration tests using fictional applicant records.

Verified behaviors:

- The offline retention report and authenticated API preview identify
  equivalent candidates when comparing the same single-tenant database
  with the same retention threshold and reference timestamp.
- The offline report is database-wide and intended for trusted local
  operators; the authenticated API preview is restricted to the
  administrator's tenant.
- Retention previews do not modify or delete applicant cases.
- Successful previews produce minimal access-audit events, distinct
  from explicit case-deletion audit events.
- Case deletion requires administrator authorization and explicit
  `confirm=DELETE`.
- Invalid case timestamps prevent successful previews without
  creating successful-preview audit events.
- If case-deletion auditing fails, the deletion transaction rolls back
  and the case remains available.

Remaining production-readiness gaps:

- No automated retention enforcement or scheduled case deletion.
- No backup-retention cleanup or comprehensive data-erasure workflow.
- No PostgreSQL retention-preview/deletion implementation.
- No demonstrated production-grade audit-log immutability or external
  audit storage.
- No complete privacy, security, compliance, disaster-recovery, or
  operational acceptance assessment.
- No validated professional pilot with real applicant data.

Readiness decision: suitable for continued local development and
fictional-data pilot preparation only. Do not process real applicant
information until the outstanding security, privacy, operational, and
professional requirements have been assessed and addressed.

### Sprint 22A — Professional pilot requirements

Sprint 22A establishes the requirements for a future professional pilot
serving licensed Canadian immigration professionals.

- Added `docs/professional-pilot-requirements.md`.
- Defined eight pilot requirement areas (P1–P8).
- Identified applicant intake, assessment review, evidence management,
  privacy, security, and operational readiness requirements.
- Established that incomplete applicant profiles must not be represented
  as fully assessed.
- Confirmed that professional review remains necessary before relying
  on immigration assessment results.

This sprint documents requirements; it does not establish production
readiness or authorize processing real applicant information.

### Sprint 22B — Professional onboarding audit improvements

Sprint 22B improves auditing for authenticated user onboarding.

- User creation records a `user_created` security event.
- The event identifies the administrator who created the user.
- Audit records remain tenant-isolated.
- User passwords are excluded from audit-event details.
- If audit persistence fails, user creation rolls back.
- Added three onboarding security regression tests.

These changes improve accountability but do not constitute a complete
professional onboarding or compliance solution.

### Sprint 22C — Saved-case applicant intake workflow

Sprint 22C introduces an authenticated, read-only intake-status endpoint
for saved fictional applicant cases.

Endpoint:

`GET /v1/workspace/cases/{case_id}/intake`

Behavior:

- Loads the latest saved applicant profile.
- Reuses the existing adaptive intake questionnaire.
- Returns missing-information questions, completion state, and warnings.
- Enforces authentication, tenant isolation, case ownership, and
  explicit access grants.
- Revoking a case grant immediately removes intake access.
- Does not modify applicant cases or create assessment snapshots.
- Recalculates intake questions after saved profile updates.

Verification:

- Six new SQLite integration tests passed.
- Existing intake and profile tests passed (15 tests).
- Full regression suite passed with `IMMIGRATION_PG_PILOT_ENABLED=1`: 329 passed, 5 skipped, 1 pre-existing dependency warning.

Limitations:

- `ready_for_review` indicates intake completeness, not immigration
  eligibility, legal approval, or professional assessment.
- Saved-case intake currently uses the SQLite workspace.
- PostgreSQL pilot parity and end-to-end professional acceptance
  testing remain outstanding.
- No production deployment or real applicant processing is authorized.

Readiness decision: continued local development and fictional-data
pilot preparation only.

### Sprint 22D — SQLite professional assessment review workflow

Added authenticated professional assessment reviews to the primary SQLite
workspace, complementing the existing optional PostgreSQL pilot workflow.

**Endpoints**

- `POST /v1/workspace/cases/{case_id}/assessments/{assessment_id}/reviews`
  creates a review in `draft` status.
- `GET /v1/workspace/cases/{case_id}/assessments/{assessment_id}/reviews`
  lists reviews for an assessment.
- `POST /v1/workspace/cases/{case_id}/assessments/{assessment_id}/reviews/{review_id}/transition`
  updates a review using optimistic version checks.

**Review lifecycle**

`draft` → `in_review` → `approved` or `rejected`.

Final review states cannot be changed. These statuses represent internal
professional review decisions, not IRCC decisions or immigration approvals.

**Security and audit**

- Authentication and existing tenant, ownership, and case-grant restrictions.
- Assessment-to-case relationship verification.
- Admin/reviewer authorization for review creation and transitions.
- Optimistic version checks and SQLite write locking for transitions.
- Case audit events for review creation and status changes.
- Foreign-key constraints linking reviews to stored assessments.

**Limitations**

- Local prototype using fictional applicant data only.
- SQLite reviews do not generate AI explanations or drafts.
- SQLite and PostgreSQL review workflows are not yet fully unified.
- No production deployment or real applicant data until security, privacy,
  operational, and professional pilot readiness requirements are satisfied.

**Validation**

Six Sprint 22D integration tests cover review creation, listing, transitions,
version protection, tenant isolation, grants, assessment relationships, and
audit events.

Full regression: 335 passed, 5 skipped, with one existing dependency
deprecation warning.

### Sprint 22E — Evidence and document readiness summary

Sprint 22E introduces a read-only document-readiness summary for the
fictional-data professional pilot.

**Endpoints**

- SQLite: `GET /v1/workspace/cases/{case_id}/document-readiness`
- PostgreSQL pilot: `GET /v1/postgres-pilot/cases/{case_id}/document-readiness`

Both endpoints reuse `app/document_readiness.py` to return:

- `total_documents`: number of registered document records.
- `status_counts`: counts for `missing`, `requested`, `submitted`,
  `verified`, and `rejected`.
- `verified_documents`: number of registered verified documents.
- `outstanding_documents`: registered documents not marked verified.
- `readiness_status`: `not_assessed`, `action_required`, or
  `all_registered_verified`.
- `notice`: a warning against interpreting document status as
  immigration eligibility or professional approval.

**Security and limitations**

- Authentication and existing case-access restrictions remain enforced.
- PostgreSQL queries execute inside tenant-scoped transactions with RLS.
- Cross-tenant and unauthorized case access must not disclose summaries.
- The endpoints do not upload, store, or inspect document file contents.
- Document records are not automatically mapped to immigration criteria.
- `all_registered_verified` means only that every currently registered
  document is marked verified. It does not establish that all required
  documents have been collected, that immigration eligibility is met,
  or that a professional has approved an assessment.
- The summary does not require an assessment snapshot and does not
  modify document records.

**Validation**

- Three SQLite readiness integration tests.
- Three new PostgreSQL fake-adapter readiness tests.
- Existing authorization regression coverage extended.
- Full regression: 341 passed, 5 skipped, one pre-existing
  Starlette/httpx deprecation warning.

This feature remains restricted to fictional applicant data and is not
production-ready.

### Sprint 22F — Privacy and Consent Withdrawal

Sprint 22F extends the professional pilot's privacy and consent controls across the SQLite workspace and optional PostgreSQL pilot.

**Consent enforcement**
- Applicant profiles include `consent_to_process`, defaulting to `false`.
- Case creation, ordinary profile updates, and new assessments require affirmative consent.
- Authorized case owners or administrators can withdraw consent using the authenticated case withdrawal endpoint with optimistic version checking.
- Withdrawal changes consent to `false`, increments the case version, and records the withdrawal timestamp and actor.
- Ordinary case updates cannot reactivate consent after withdrawal.

**SQLite safeguards**
- Consent withdrawal records case and security audit events.
- Withdrawal and auditing occur in one transaction; audit failures roll back the withdrawal.
- Tenant isolation and ownership restrictions apply.
- Case deletion removes dependent assessment reviews before assessments, preserving referential integrity.

**PostgreSQL safeguards**
- Migration `postgres/009_consent_withdrawal.sql` introduces withdrawal metadata and tenant-scoped audit records.
- Forced row-level security protects consent audit records.
- Restricted audit-function ownership separates audit insertion privileges from the application runtime.
- Database triggers guard against modifying or reversing recorded withdrawals.
- The PostgreSQL API rejects ordinary case updates after withdrawal.

**Validation**
- Full regression: 355 passed, 5 skipped, 1 pre-existing deprecation warning.
- PostgreSQL consent tests use simulated database adapters.
- Migration security checks are structural; migration execution and trigger behaviour have not yet been verified against a live PostgreSQL instance.

**Current limitations**
- Consent withdrawal does not automatically delete applicant records.
- Existing documents, assessments, and audit records remain subject to separate retention and deletion policies.
- This sprint does not establish a complete processing freeze across every document, evidence, or review operation.
- The system remains a development prototype using fictional applicant data, not a production-ready immigration compliance platform.

### Sprint 22G — Professional Assessment Output and Review Transparency

Sprint 22G improves the existing preliminary assessment PDF for the
fictional-data professional pilot. The report now explicitly discloses
the professional review state associated with its saved assessment snapshot.

**Endpoint**

- SQLite: `GET /v1/workspace/cases/{case_id}/reports/latest.pdf`

**Professional review transparency**

- Reports without an associated review state:
  `No professional review recorded.`
- Reports with reviews display the latest recorded review status,
  total review count, and a breakdown of recorded review statuses.
- Completed reviews can display reviewer ID and review date.
- When multiple reviews exist, the report explicitly warns that the
  latest status does not represent unanimous professional approval.
- Conflicting decisions remain visible through status counts, such as
  `approved: 1; rejected: 1`.
- Internal review status is explicitly distinguished from an IRCC
  decision or immigration approval.

**Assessment snapshot integrity**

- Review records are retrieved for the specific assessment snapshot
  included in the PDF.
- Approval of an older assessment is not inherited by a subsequently
  saved assessment.
- Generating the PDF does not change the underlying assessment or
  professional review decisions.

**Security**

- Existing authentication, tenant isolation, ownership, and case-grant
  restrictions remain enforced.
- Unauthorized or cross-tenant PDF requests are rejected.
- The PDF continues to use a pseudonymous applicant identifier rather
  than exporting the full applicant profile.
- Existing PDF response safeguards remain in place, including
  `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

**Validation**

- Six Sprint 22G integration tests cover missing, approved, rejected,
  and conflicting reviews; assessment snapshot isolation; and
  cross-tenant and unauthenticated access restrictions.
- Full regression with `IMMIGRATION_PG_PILOT_ENABLED=1`:
  361 passed, 5 skipped, 2 dependency deprecation warnings.
- PostgreSQL pilot tests use simulated adapters; this validation does
  not establish successful operation against a live PostgreSQL server.

**Limitations**

- The PDF reflects recorded internal review states; it does not
  establish immigration eligibility, legal advice, or IRCC approval.
- Multiple professional review decisions are summarized, not
  automatically reconciled into a binding final decision.
- The PDF reporting enhancement applies to the SQLite workspace.
  Equivalent PostgreSQL PDF reporting is not implemented by this sprint.
- PDF text extraction tests currently use the installed deprecated
  `PyPDF2` library; a future dependency update may be appropriate.
- Fictional applicant data only. Production deployment requires
  independent security, privacy, operational, and professional review.

### Sprint 22H — End-to-End Professional Pilot Validation

Sprint 22H adds automated end-to-end integration coverage for the
fictional-data professional pilot using existing SQLite workspace APIs.

**Professional pilot scenario**

- Authenticate a fictional professional pilot administrator using the
  existing bearer-token authentication workflow.
- Create a fictional applicant case with affirmative processing consent.
- Retrieve adaptive intake questions identifying missing applicant data.
- Save a preliminary immigration assessment snapshot.
- Register fictional evidence and document metadata.
- Confirm outstanding documents are reported as requiring action.
- Retrieve the assessment-specific document checklist.
- Create and transition a professional review through
  `draft -> in_review -> rejected`.
- Generate a PDF disclosing the professional review outcome and
  distinguishing it from an IRCC decision.
- Verify case audit events for major workflow operations.
- Confirm unauthenticated PDF access is denied.

**Tenant isolation**

- Separate fictional firms authenticate independently.
- Cross-tenant access to case details, intake, assessments, evidence,
  documents, readiness, checklist, reviews, PDF, and audit is denied.
- Cross-tenant review creation is rejected.
- The owning firm retains access to its own case.

**Consent safeguards**

- Case creation without affirmative consent is rejected.
- Authorized consent withdrawal records the actor and timestamp,
  increments the case version, and generates an audit event.
- New assessment snapshots and ordinary case updates are blocked
  after consent withdrawal.
- Repeated withdrawal attempts are rejected.
- Previously saved assessments remain subject to separate retention
  and deletion policies.

**Validation**

- Three new end-to-end integration tests.
- Full regression:
  `IMMIGRATION_PG_PILOT_ENABLED=1 python -m pytest -q`
- Result: 364 passed, 5 skipped, 2 dependency deprecation warnings.
- PostgreSQL pilot regression tests use simulated adapters; no live
  PostgreSQL deployment is validated by this sprint.

**Limitations**

- All applicant and firm information is fictional.
- This sprint validates existing SQLite API workflows, not a
  production user interface or live professional pilot.
- Professional review rejection is an internal workflow decision,
  not an IRCC decision or a determination of immigration eligibility.
- Document status does not automatically establish eligibility,
  completeness of required evidence, or professional approval.
- Consent withdrawal does not yet enforce a complete processing
  freeze across every evidence, document, and review operation.
- Security, privacy, retention, operational readiness, and
  professional oversight require further validation before
  production use with real applicant information.

### Sprint 22I — Consent enforcement across professional workflows

Sprint 22I extends active applicant-consent checks to eight additional
SQLite workspace mutations:

- Create and transition professional assessment reviews.
- Add and update evidence metadata.
- Register and review document metadata.
- Reassign case ownership and grant new case access.

After consent withdrawal, these operations return HTTP 409 with a
consent-related explanation. The checks run after case-access validation,
so unauthorized tenants do not receive information about consent status.

Authorized historical reads remain available. Administrators can still
revoke existing access, and the consent guard does not intentionally
restrict audit inspection, retention, or deletion workflows.

Regression coverage includes a fictional end-to-end withdrawal scenario
and cross-tenant isolation checks. The full test suite completed with
366 passed, 5 skipped, and 2 dependency warnings.

Limitations: this is prototype validation using fictional applicant data.
The new enforcement tests exercise the SQLite workspace API. Live
PostgreSQL pilot validation, concurrency testing, and a comprehensive
privacy/security review remain necessary before production deployment.

### Sprint 22J — Consent concurrency hardening

Sprint 22J strengthens SQLite consent-withdrawal enforcement for
professional pilot workflows.

- Uses `BEGIN IMMEDIATE` to serialize consent withdrawal and eight
  consent-protected processing mutations.
- Performs initial case-access validation before acquiring the write
  lock, preserving denied-access security auditing.
- Reloads case state under the write lock before checking consent
  or applying mutations.
- Preserves HTTP 404 for unauthorized case access and HTTP 409
  for processing attempts after consent withdrawal.
- Keeps historical reads, access revocation, retention, and deletion
  outside the applicant-processing consent guard.
- Adds three concurrency-related regression tests, including an
  overlapping HTTP evidence-creation request.

Validation:
`IMMIGRATION_PG_PILOT_ENABLED=1 python -m pytest -q`

Result: 369 passed, 5 skipped, 2 warnings.

Scope: SQLite professional-pilot hardening. PostgreSQL concurrency
parity and live PostgreSQL validation remain separate work.

### Sprint 22K — PostgreSQL consent enforcement parity

PostgreSQL pilot processing mutations now enforce active applicant consent
under a locked case row.

- Added a shared consent guard that rejects processing when
  `consent_withdrawn_at` is set or the applicant profile has
  `consent_to_process=False`.
- Added consent checks to document registration, document review,
  professional review creation, and professional review transitions.
- Professional review creation and transitions now acquire a PostgreSQL
  case-row lock (`SELECT ... FOR UPDATE`) before checking consent.
- Existing assessment creation retains its active-consent validation
  and case-row lock.
- Updated legacy mocked PostgreSQL fixtures to use fictional applicants
  with active consent.
- Added seven regression tests covering consent decisions and the
  required locking/guard sequence.

**Validation:** `IMMIGRATION_PG_PILOT_ENABLED=1 python -m pytest -q`
completed with **376 passed, 5 skipped, 2 warnings**.

**Limitation:** PostgreSQL tests use mocked database behavior and static
source checks. Actual PostgreSQL transaction concurrency, row-lock
contention, and database-level enforcement have not been validated
against a live PostgreSQL instance.

### Sprint 22L — PostgreSQL consent enforcement behavioral tests

Added four behavioral regression tests using existing fictional PostgreSQL
test adapters to verify that withdrawn applicant consent prevents processing
mutations without changing stored records.

Covered operations:

- Document creation: returns HTTP 409 without inserting a document.
- Document review: returns HTTP 409 without modifying document metadata.
- Professional review creation: returns HTTP 409 without creating a review
  or audit event.
- Professional review transition: returns HTTP 409 without changing review
  status, version, or audit history.

Four additional source-level assertions verify that all four protected operations request a PostgreSQL case-row lock.

**Validation:** `IMMIGRATION_PG_PILOT_ENABLED=1 python -m pytest -q`
completed with **384 passed, 5 skipped, 2 warnings**.

**Limitations:** These tests use mocked PostgreSQL adapters. They validate
application-level behavior but do not prove actual PostgreSQL row-lock
contention, transaction isolation, or concurrent consent withdrawal safety.
Live PostgreSQL integration testing remains future work.

### Sprint 22M — Live PostgreSQL consent withdrawal and concurrency validation

Sprint 22M verifies PostgreSQL consent withdrawal against a running
PostgreSQL 16 laboratory database using fictional applicant data.

**Database validation**

- Applied migration `postgres/009_consent_withdrawal.sql` after taking
  and verifying a pre-migration database backup.
- Verified withdrawal metadata, audit triggers, and row-level security.
- Confirmed that withdrawal records the actor and timestamp, increments
  the case version, and creates one audit event.
- Confirmed that repeated withdrawal returns HTTP 409 without modifying
  the case or creating another audit event.

**Concurrency validation**

- Added `tests/test_sprint22m_postgres_consent_live.py`.
- Verified that document creation waits for a PostgreSQL case-row lock.
- Confirmed that document creation returns HTTP 409 after withdrawal
  commits, with no document inserted.
- Confirmed exactly one withdrawal audit event remains.
- Tests use fictional tenants and clean up their database records.

**Live integration-test requirements**

A local PostgreSQL laboratory with migrations through 009, a restricted
application login, and these environment variables:

- `IMMIGRATION_PG_PILOT_ENABLED=1`
- `IMMIGRATION_PG_LIVE_TESTS=1`
- `IMMIGRATION_PG_PILOT_DATABASE_URL` with restricted login credentials.

Never commit credentials or real applicant information.

Run the live tests:

    python -m pytest tests/test_sprint22m_postgres_consent_live.py -v --tb=short

Run the full regression suite:

    python -m pytest -q --tb=short

**Verified December 20, 2026:** 391 passed, 0 failed, 0 skipped,
with 8 non-blocking deprecation warnings.

**Limitations:** Local laboratory validation only, not a production
security certification. The concurrency test covers document creation
competing with consent withdrawal, not every possible transaction
interleaving. Withdrawal does not automatically delete applicant records.

### Sprint 22N — Live PostgreSQL security boundary validation

Sprint 22N adds automated security regression tests against the running
PostgreSQL 16 laboratory using the restricted application login and fictional
tenant data.

**Security checks**

- Tenant isolation: a tenant can read its own case but cannot read or update
  another tenant's case. A new transaction without tenant context cannot
  access either case.
- Consent audit integrity: the application login has SELECT permission but
  lacks direct INSERT, UPDATE, and DELETE privileges on consent withdrawal
  audit records.
- Row-level security: the restricted login has neither superuser nor
  BYPASSRLS privileges. Attempting to query protected cases with
  `row_security = off` fails with PostgreSQL SQLSTATE 42501.
- Schema protection: the application login does not own the protected cases
  or consent audit tables, is not a member of their owner role, and lacks
  CREATE permission on the tenant_app schema.
- Consent safeguards: the withdrawal guard and audit triggers are enabled.

**Automated tests**

Added `tests/test_sprint22n_postgres_security_live.py` containing four
live PostgreSQL security regression tests.

Run the security tests:

    python -m pytest tests/test_sprint22n_postgres_security_live.py -v --tb=short

Run the complete regression suite:

    python -m pytest -q --tb=short

**Verified December 20, 2026:** 395 passed, 0 failed, 0 skipped,
with 8 non-blocking dependency deprecation warnings.

**Limitations:** These checks validate selected PostgreSQL security
boundaries in a local laboratory, not production security certification.
The application login can set the session's tenant context, so PostgreSQL
RLS alone does not authenticate tenant identity. The application must
derive tenant context from trusted authentication and authorization.
The tests do not exhaustively cover SQL injection, compromised application
credentials, all database permissions, or every possible attack path.


### Sprint 22O — Authenticated PostgreSQL tenant boundary

Sprint 22O adds a live PostgreSQL integration regression test
(`tests/test_sprint22o_tenant_auth_live.py`) covering the boundary
between authenticated HTTP sessions and PostgreSQL tenant isolation.

Verified behavior:

- Two fictional firms authenticate using real bearer tokens.
- Each firm can list its own PostgreSQL cases but not the other's.
- Forged `X-Tenant-ID` headers and `tenant_id` query parameters
  cannot override the authenticated tenant in the tested endpoints.
- Cross-tenant case retrieval returns HTTP 404.
- Logging out revokes subsequent PostgreSQL API access using that token.
- Disabling an account prevents further PostgreSQL API access.
- Revoking Firm A's session does not invalidate Firm B's session.

Validation: **396 passed, 0 failed, 0 skipped, 9 warnings**
with live PostgreSQL tests enabled.

Security limitations:

- These tests cover selected HTTP authentication and tenant-isolation
  paths, not every endpoint or possible attack.
- PostgreSQL RLS depends on the application correctly deriving tenant
  identity from authenticated server-side state.
- As documented in Sprint 22N, a compromised restricted database login
  may be able to set `app.tenant_id` arbitrarily. HTTP authentication
  tests do not eliminate that database-level trust limitation.
- Production deployment still requires appropriate credential isolation,
  transport security, auditing, and operational security controls.

### Sprint 22P — PostgreSQL tenant context trust boundary

Sprint 22P investigates the security boundary between authenticated
FastAPI sessions and PostgreSQL row-level security.

Verified behavior:

- The restricted PostgreSQL application login can modify `app.tenant_id`.
- Transaction-local tenant context clears after connection reuse.
- Authenticated HTTP tenant isolation does not independently prevent
  tenant impersonation through arbitrary SQL execution using the
  restricted application database connection.

Security limitation: the existing shared-login `tenant_app` architecture
does not independently authenticate tenant identity at the database
level. The tested HTTP endpoints remain separately protected by
server-side authentication.

See `docs/sprint22p_tenant_context_security.md`.

### Sprint 22Q — Database-enforced tenant identity prototype

Sprint 22Q introduces an isolated `tenant_identity_lab` schema using
PostgreSQL-authenticated login identity instead of a mutable tenant
session setting.

Implemented and tested:

- Protected database-login-to-tenant mapping.
- Tenant resolution using `session_user`.
- A least-privilege `SECURITY DEFINER` identity function.
- `ENABLE` and `FORCE ROW LEVEL SECURITY`.
- Cross-tenant read and write restrictions.
- Rejection of unauthorized role switching and tenant mapping access.
- Identity preservation across physical connection reuse.

Validation at this milestone:

- 16 opt-in live security tests passed.
- 414 full regression tests passed, with 9 warnings.

The prototype does not modify the existing `tenant_app` schema or
resolve its shared-login vulnerability. It also does not establish
independently authenticated individual audit actor identity.

See `docs/sprint22q_database_identity_hardening.md`.

### Sprint 22R — Trusted tenant identity architecture

Sprint 22R documents the threat model and evaluates three candidate
architectures:

- Per-tenant PostgreSQL-authenticated identities.
- Shared database login with verified authorization assertions.
- Dedicated trusted database access service.

Per-tenant database identities are the preliminary preferred baseline,
based on Sprint 22Q's laboratory results.

Status: architecture proposal only. No production architecture has
been approved or integrated.

Remaining requirements include trustworthy actor attribution,
credential lifecycle management, connection limits, privilege review,
and adversarial integration testing.

See `docs/sprint22r_trusted_tenant_architecture.md`.

### Sprint 22S — Tenant-authenticated connection manager

Sprint 22S introduces the isolated `TenantConnectionManager` prototype.

Capabilities include:

- Lazy, tenant-specific PostgreSQL connection pools.
- Tenant-specific authenticated database logins.
- Unknown-tenant and credential-mismatch rejection.
- Verification of `session_user` and database-resolved tenant UUID.
- Pool retirement after failed identity verification.
- Explicit connection-pool shutdown.

Seven opt-in live PostgreSQL integration tests passed.

This manager is not integrated into existing FastAPI routes and does
not migrate the existing `tenant_app` RLS policies.

See `docs/sprint22s_tenant_connection_manager.md`.

### Sprint 22T — Concurrent tenant pool lifecycle

Sprint 22T hardens the connection manager's concurrency behavior.

Implemented protections include:

- Synchronized lazy pool creation.
- Active transaction tracking.
- Shutdown coordination across concurrent callers.
- Deferred pool retirement until active use completes.
- Wake-up of shutdown waiters after closure errors.
- Attempted closure of all registered pools despite individual errors.
- Aggregated pool closure errors using `ExceptionGroup`.

Validation at this milestone:

- 7 deterministic concurrency tests passed.
- 7 Sprint 22S live PostgreSQL integration tests passed.
- 428 full regression tests passed, with 9 warnings.

Remaining limitations include the absence of a global connection
budget, production FastAPI integration, and trustworthy individual
actor attribution.

See `docs/sprint22t_pool_concurrency.md`.

### Sprint 22U — Tenant credential rotation and validation

Sprint 22U extends the laboratory connection manager with credential
rotation and validation safeguards.

The implementation and regression tests address credential consistency,
connection-pool lifecycle behavior, and failure handling during
credential changes.

A failed pool closure must not be treated as a successful credential
rotation. Existing credentials must remain usable where the tested
failure-recovery contract requires it.

Primary regression files:

- `tests/test_sprint22u_credential_rotation.py`
- `tests/test_sprint22u_credential_validation_live.py`

These safeguards do not constitute a production credential management
system. Secure provisioning, secret storage, revocation, and operational
recovery require additional design and verification.

### Sprint 22V — Connection pool closure lifecycle hardening

Sprint 22V strengthens cleanup failure handling in the laboratory
tenant connection manager.

Implemented protections include:

- Retaining tenant retirement barriers after failed identity-mismatch
  pool closure.
- Tracking unresolved pool closure failures.
- Retaining failed pools for shutdown diagnostics.
- Reporting cleanup uncertainty rather than treating a successful
  retry or no-op as proof of complete cleanup.
- Preserving the tested credential-rotation replacement-pool behavior.
- Reporting repeated shutdown closure failures.

Six new lifecycle regression tests were introduced in
`tests/test_sprint22v_connection_lifecycle.py`.

Validation: **455 passed, 9 dependency warnings** in the complete
regression suite, with staged whitespace checks passing.

Important limitation: the implementation cannot independently prove
that PostgreSQL connection resources were fully released after a
partial pool closure failure. Unresolved cleanup remains a diagnostic
and operational recovery concern.

### Current development status — After Sprint 22V

The Canadian Immigration Assessment Agent remains a fictional-data
laboratory prototype intended to support future professional pilot
validation.

The current implementation includes professional intake and review
workflows, consent safeguards, PostgreSQL isolation experiments,
and an isolated tenant-authenticated connection manager.

**Not production-ready:**

- The existing FastAPI `tenant_app` PostgreSQL path still relies on
  mutable tenant context under its shared database login.
- The database-authenticated tenant connection manager is not
  integrated into the existing production-facing API paths.
- Independently trustworthy individual audit actor identity remains
  unresolved.
- Production credential provisioning, rotation, revocation, and
  recovery procedures are incomplete.
- Global database connection limits, cleanup verification, security
  review, and operational readiness require further work.

Do not process real applicant information using these unapproved
laboratory components.

Documentation maintenance: future implementation sprints should
update the README with verified changes, test results, limitations,
and links to detailed technical documentation.

### Sprint 22X — Global tenant pool admission budget

Sprint 22X adds an optional `max_tenant_pools` limit to the isolated
tenant-authenticated PostgreSQL connection manager.

Admission accounting includes registered, retired, closing, and
failed-closure pools. Concurrent tenant admission is serialized,
and unresolved cleanup does not silently release capacity.

Eight new deterministic regression tests were added.

Validation: **463 passed, 9 dependency warnings**.

Important limitation: this controls the number of tenant pool
objects, not the total number of physical PostgreSQL connections.
Fair admission, automatic eviction, verified cleanup recovery,
and production integration remain outside this sprint.

Technical details:
`docs/sprint22x_global_pool_budget.md`

### Sprint 22Y — Conservative PostgreSQL connection budget

Sprint 22Y adds an optional `max_connections` reservation budget
to the tenant-authenticated PostgreSQL connection manager.

Each tenant pool reserves its configured maximum connection capacity.
Standalone credential-validation connections reserve additional slots.

Admission checks are synchronized under the manager's condition lock.
Uncertain connection cleanup retains capacity and produces shutdown
diagnostics without indefinitely blocking shutdown.

The implementation preserves previous tenant-pool shutdown error
messages for backward compatibility.

Validation: 12 new tests; full suite 475 passed, 9 warnings.

See `docs/sprint22y_physical_connection_budget.md` for architecture,
resource-accounting assumptions, concurrency behavior, and limitations.

This remains a fictional-data laboratory prototype, not integrated
with FastAPI routes and not production-ready.

### Sprint 22Z — Connection budget observability

Sprint 22Z completes the Sprint 22 connection-management
stabilization work.

The tenant connection manager now provides a thread-safe,
read-only `capacity_snapshot()` API for manager-local
connection reservations and lifecycle diagnostics.

Snapshots account for registered, retired, closing,
shutdown-in-progress, and failed-close pools, alongside
active and uncertain credential-validation connections.

Diagnostics contain no tenant credentials or identifiers.

Validation: 10 new tests; full suite 485 passed,
9 dependency warnings.

See `docs/sprint22z_connection_budget_observability.md`.

This remains a fictional-data laboratory prototype.
FastAPI integration and production readiness are outside
the scope of Sprint 22.

### Sprint 23A — PostgreSQL manager integration boundary

An opt-in transaction-provider selector is available for the
authenticated PostgreSQL pilot case-list route.

The existing PostgreSQL adapter remains the default. During Sprint 23A,
manager-backed access was intentionally unconfigured and failed closed.
Sprint 23B subsequently implemented explicitly configured, opt-in
manager-backed case listing.

See [Sprint 23A integration architecture](docs/sprint23a_integration_architecture.md)
for security boundaries, test results, and remaining work.

### Sprint 23B — Tenant-scoped PostgreSQL case listing (completed)

Sprint 23B integrates tenant-specific PostgreSQL connections into the
authenticated PostgreSQL pilot case-list endpoint.

**Implemented capabilities:**

- Explicit opt-in through `IMMIGRATION_PG_MANAGER_LIST_ENABLED=1`.
- Tenant-specific credentials configured through `IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE`.
- Database-authenticated tenant identity with PostgreSQL row-level security (RLS).
- Tenant isolation independent of client-controlled `app.tenant_id` settings.
- Column-level SELECT privileges restricted to six required case-list fields.
- FastAPI lifespan cleanup and configuration validation.
- Fail-closed behavior for missing or invalid manager configuration.
- Live PostgreSQL isolation, authorization, and HTTP integration tests.
- Existing shared PostgreSQL adapter retained for other pilot endpoints.

**Database migrations:**

- `postgres/013_manager_case_list_rls.sql`
- `postgres/014_manager_reader_least_privilege.sql`

Both migrations are required for the intended Sprint 23B permission model.

**Validation results:**

- Full regression suite: **465 passed, 49 skipped**.
- Combined Sprint 23B integration suite: **29 passed**.
- GitGuardian security check: **passed**.

**Status:** Completed December 22, 2026.

Merged through [PR #74](https://github.com/lightninglife/immigration-assessment-agent/pull/74).

**Remaining limitations:**

This implementation is intended for a fictional-data PostgreSQL laboratory.
Manager-backed case listing remains explicitly opt-in, and production
deployment remains blocked pending further security review.

Sprint 23C subsequently added final-component credential-file symlink
protection, same-descriptor validation and reading, and fail-closed
shutdown handling. Parent-directory security and verified recovery from
failed pool cleanup remain future work.

### Sprint 23C — PostgreSQL operational hardening (completed)

Sprint 23C strengthens the opt-in tenant-specific PostgreSQL
connection manager introduced in Sprint 23B.

**Implemented capabilities:**

- Reject symbolic links in the final credential-file path component.
- Use Linux `O_NOFOLLOW` to prevent following final-component symlinks.
- Validate credential-file type, permissions, and ownership with `fstat()`.
- Read credentials through the same validated file descriptor.
- Retain the cached manager when shutdown fails.
- Prevent manager reuse and repeated shutdown after cleanup failure.
- Preserve failed-shutdown state for diagnostics until process restart.
- Add regression tests for file replacement and shutdown failure.

**Security limitations:**

- The file-opening hardening targets Linux/WSL.
- Parent-directory symlinks and directory trust require separate review.
- Replacing the file does not reload an already-cached manager.
- Failed pool cleanup is not automatically retried or guaranteed complete.
- Production deployment remains blocked pending further review.

**Validation:**

- Full regression suite: 472 passed, 49 skipped.
- Sprint 23C shutdown tests: 3 passed.
- Existing PostgreSQL pilot remains explicitly opt-in.

### Sprint 23D — PostgreSQL credential directory security and lifecycle verification

Sprint 23D extends the opt-in PostgreSQL tenant manager's credential
loading protections and adds concurrent lifecycle regression tests.

**Implemented capabilities:**

- Require absolute, canonical credential paths without empty, `.` or `..` components.
- Reject symbolic links in parent directories using descriptor-relative traversal.
- Open each path component with Linux `O_NOFOLLOW` and `O_DIRECTORY`.
- Validate parent-directory ownership and permissions using `fstat()`.
- Reject group- or world-writable parent directories except root-owned
  directories with mode `01777`.
- Retain Sprint 23C credential-file ownership, permission and type checks.
- Close opened directory descriptors through `ExitStack`.
- Verify concurrent provider initialization reuses one manager.
- Verify provider initialization and shutdown synchronization.

**Security and operational limitations:**

- This implementation targets Linux/WSL and requires supported POSIX flags.
- Root-owned `01777` directories are permitted by policy; this does not
  establish that every such directory is appropriate for secrets.
- WSL-mounted filesystem permissions may not fully represent Windows ACLs.
- Existing manager instances do not automatically reload changed credentials.
- Provider-level locking tests do not establish safety for every in-flight
  database operation during shutdown.
- Failed connection-pool cleanup still requires manual recovery and restart.
- Production deployment remains blocked pending further security review.
- Only fictional credentials and applicant data are permitted in this pilot.

**Validation:**

- Sprint 23D directory security tests: 6 passed.
- Sprint 23D provider concurrency tests: 2 passed.
- Combined lifecycle/security regression tests: 14 passed.
- Full regression suite: 480 passed, 49 skipped, 2 dependency warnings.
- PostgreSQL manager-backed case listing remains explicitly opt-in.

**Status:** Implementation verified locally; PR pending.

### Sprint 23E — PostgreSQL manager shutdown recovery verification

Sprint 23E strengthens the opt-in PostgreSQL tenant connection
manager's fail-closed shutdown behavior.

- A successful shutdown remains idempotent.
- A failed pool shutdown retains persistent manager-level failure state.
- Subsequent shutdown callers receive a failure instead of silently
  interpreting incomplete cleanup as success.
- Concurrent shutdown callers observe the completed shutdown state
  and its failure status together.
- An interruption during the pool-cleanup loop propagates while
  retaining failed-shutdown state.
- The provider retains its manager reference after cleanup failure
  and refuses further manager reuse.
- Uncertain pool closures remain included in connection-capacity
  accounting.
- Tested top-level diagnostics and capacity snapshots do not expose
  fictional tenant credentials.

Recovery after uncertain cleanup requires operator investigation
and a controlled application restart. The manager does not
automatically retry uncertain pool closures.

Scope limitations:

- These tests use fictional credentials and fake connection pools.
- They do not establish recovery from process termination, operating
  system crashes, or every possible interruption during shutdown.
- The PostgreSQL manager remains an opt-in laboratory capability,
  not a production-readiness certification.

### Sprint 24A — HTTP and PostgreSQL tenant-isolation verification

Sprint 24A adds regression and live integration tests for the
PostgreSQL pilot's tenant-isolation boundaries.

**HTTP regression coverage**
- Authenticated session tenant context takes precedence over
  client-supplied `tenant_id` query parameters.
- Missing or invalid bearer tokens are rejected before database access.
- Foreign-case denial propagates through case and related-resource routes.
- A simulated tenant-aware database verifies the application's handling
  of inaccessible case records.

**Live PostgreSQL manager coverage**
- Tenant-specific PostgreSQL logins retrieve only their own case records.
- Changing the legacy `app.tenant_id` setting does not change visibility
  under the database-authenticated manager.
- Unknown tenants are rejected.
- Sensitive case columns are not accessible to the manager reader.
- INSERT, UPDATE, and DELETE privileges are unavailable to manager logins.
- UPDATE attempts against both own-tenant and foreign-tenant cases fail.

**Security limitations**
- The manager-backed implementation currently covers optional case
  listing, not every PostgreSQL workspace operation.
- Existing live HTTP manager tests override authentication dependencies;
  they do not establish complete login-to-database integration.
- Legacy PostgreSQL pilot routes still rely on a mutable database tenant
  context controlled by the trusted application.
- The new live write tests verify database privilege restrictions,
  not write-specific RLS filtering.
- The HTTP tenant-aware fake is not a substitute for live RLS testing.

All live tests use fictional data and require explicit opt-in.
No production database or paid infrastructure is required.

### Sprint 24B — Secure manager-backed case and document reads

Sprint 24B extends the opt-in PostgreSQL tenant connection manager
beyond case listing to three authenticated, read-only endpoints:

- `GET /v1/postgres-pilot/cases/{case_id}`
- `GET /v1/postgres-pilot/cases/{case_id}/documents`
- `GET /v1/postgres-pilot/cases/{case_id}/document-readiness`

**Configuration**

- `IMMIGRATION_PG_PILOT_ENABLED=1` enables the PostgreSQL pilot routes
  when configured before application import.
- `IMMIGRATION_PG_MANAGER_READS_ENABLED=1` opts the three endpoints
  into the tenant-specific connection manager.
- `IMMIGRATION_PG_MANAGER_CREDENTIALS_FILE` supplies the existing
  secure manager credential-file configuration.
- `IMMIGRATION_PG_MANAGER_LIST_ENABLED=1` independently enables
  manager-backed case listing.

When manager-backed reads are disabled, the three endpoints retain
their legacy adapter behavior. When enabled, missing or invalid manager
configuration fails closed rather than falling back to the legacy adapter.

**Database migration**

`postgres/015_manager_case_document_reads.sql`

Requires migrations 001 through 014. The migration:

- Grants the manager reader SELECT access to `profile_json` and
  `fsw_json` in addition to previously approved case-list fields.
- Grants SELECT access to approved document metadata columns.
- Applies document SELECT row-level security using the
  database-authenticated tenant identity.
- Enables and forces RLS on the document table.
- Does not grant document or case write privileges.

The migration must be reviewed and applied explicitly in the
disposable fictional PostgreSQL laboratory before enabling the feature.

**Authorization and isolation**

- Case visibility remains restricted by tenant and case ownership.
- Administrators can access cases within their own tenant.
- Reviewers cannot access unowned cases.
- Cross-tenant case and document requests are rejected.
- Anonymous requests are rejected before accessing case data.
- Manager failures do not trigger a legacy-adapter fallback.
- Existing PostgreSQL write endpoints remain on the legacy adapter.

**Verification**

- Live PostgreSQL manager, RLS, and least-privilege tests.
- Live HTTP case-detail, document-list, and readiness tests.
- Cross-tenant and case-ownership denial tests.
- Anonymous-access and manager-failure tests.
- Feature-flag independence and migration contract tests.
- Full regression: **543 passed, 40 skipped, 0 failed**.
- Two dependency deprecation warnings.

**Security limitations**

- Validation uses fictional applicant data and disposable local PostgreSQL.
- Authentication dependency overrides in selected HTTP tests do not
  establish complete production login-to-database integration.
- Manager-backed reads are opt-in; other workspace operations may
  continue using the legacy adapter and its trusted tenant context.
- Manager failure tests establish no legacy fallback, not a finalized
  production HTTP error-handling policy.
- Production deployment remains blocked pending security,
  configuration, operational, and privacy review.

Implementation: [PR #80](https://github.com/lightninglife/immigration-assessment-agent/pull/80).

### Sprint 24C — Manager-backed PostgreSQL assessment history reads

Sprint 24C adds opt-in manager-backed reads for:

- `GET /v1/postgres-pilot/cases/{case_id}/assessments`

Feature flags:

- `IMMIGRATION_PG_PILOT_ENABLED=1` enables PostgreSQL pilot routes.
- `IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED=1` enables
  manager-backed assessment listing.
- When disabled, the existing adapter and authorization path remain active.
- Other PostgreSQL manager feature flags remain independent.

Migration:

- Apply `postgres/016_manager_assessment_reads.sql` after migrations 001–015.
- Grants SELECT on `id`, `case_id`, and `result_json` only.
- Uses PostgreSQL-authenticated tenant identity for assessment RLS.
- Preserves the existing legacy application policy.
- Enables and forces row-level security.

Response compatibility:

- Preserves the `items` response structure.
- Preserves stored assessment snapshot fields and IDs.
- Computes freshness as `current`, `stale`, or `unknown`.
- Includes `current_case_version`.
- Orders assessments by creation time descending, then ID descending.

Security boundaries:

- Applies only to assessment history listing.
- Does not migrate assessment writes or other endpoints.
- Enforces tenant and case visibility restrictions.
- Does not fall back to the legacy adapter on manager failure.
- Manager credentials cannot modify assessment records.
- Uses fictional data in a disposable PostgreSQL laboratory.

Validation:

- Simulated response-parity and feature-flag tests.
- Live PostgreSQL RLS and authorization tests.
- Populated assessment-history integration tests.
- Full regression: 561 passed, 40 skipped, 2 warnings.

Rollback:

Disable `IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED`
to restore the legacy assessment-listing path.

Database permissions can remain in place during application rollback.
Any later privilege removal should use a separately reviewed migration.

### Sprint 24D — Manager-backed PostgreSQL assessment writes

Sprint 24D introduces independently opt-in, manager-backed persistence
for:

- `POST /v1/postgres-pilot/cases/{case_id}/assessments`

#### Feature flags

- `IMMIGRATION_PG_PILOT_ENABLED=1` enables PostgreSQL pilot routes.
- `IMMIGRATION_PG_MANAGER_ASSESSMENT_WRITES_ENABLED=1` enables
  tenant-authenticated manager connections for assessment writes.
- `IMMIGRATION_PG_MANAGER_ASSESSMENT_READS_ENABLED=1` independently
  enables manager-backed assessment history reads.

When the assessment-write flag is disabled, the existing legacy
adapter path remains unchanged.

When enabled, manager failures do not fall back to the legacy adapter.

#### Database migration

Apply `postgres/017_manager_assessment_writes.sql` after migrations
001–016 in the disposable PostgreSQL laboratory.

The migration creates:

- A dedicated `NOLOGIN`, `NOBYPASSRLS` function-owner role.
- Tenant-scoped RLS policies for assessment persistence.
- A restricted `SECURITY DEFINER` function,
  `tenant_app.persist_manager_assessment(...)`.
- Atomic case-version, consent, and assessment-input validation
  before inserting an assessment.

Tenant login roles do not receive direct case UPDATE privileges.

#### HTTP behavior

The manager-backed write path preserves existing application-level
role and case-owner authorization.

Known database conflicts return HTTP `409`:

- Stale case version.
- Stale assessment inputs.
- Withdrawn or inactive consent.

Unexpected database failures propagate without silent fallback.

#### Validation

Sprint 24D was validated using fictional records in the disposable
PostgreSQL laboratory.

The full regression suite completed with:

- 578 passed.
- 40 skipped.
- 2 existing dependency warnings.

Live HTTP tests cover successful persistence, tenant isolation,
unauthorized roles, non-owner access, unknown tenants, manager
unavailability, and simulated database-conflict translation.

Database-level tests separately verified stale-version, stale-input,
and withdrawn-consent rejection.

#### Limitations

This remains a laboratory implementation and is not production-approved.

PostgreSQL RLS provides tenant isolation; application-level user
authorization remains the responsibility of FastAPI.

The current HTTP conflict tests simulate PostgreSQL errors rather
than reproducing concurrent transaction races.

Disabling the manager assessment-write flag restores the legacy
assessment-write path.

### Sprint 24E — PostgreSQL assessment concurrency validation (completed)

Sprint 24E adds live PostgreSQL concurrency regression tests for
manager-backed assessment persistence introduced in Sprint 24D.

The tests use real PostgreSQL transactions and row-level locks rather
than simulated database conflicts.

#### Concurrency scenarios

- **Case-lock rollback:** An assessment write waits for a competing
  transaction holding the case row lock. After that transaction rolls
  back, assessment persistence succeeds.
- **Committed version change:** A competing transaction increments
  the case version and commits while an assessment write is waiting.
  The waiting assessment rejects the stale version.
- **Committed consent withdrawal:** A competing transaction withdraws
  consent and commits while an assessment write is waiting.
  The waiting assessment is rejected, and the consent-withdrawal
  audit event is verified.

#### Test implementation

- Test file: `tests/test_sprint24e_concurrency_live.py`.
- Uses real PostgreSQL row locks and concurrent transactions.
- Confirms assessment writers reach a database lock wait.
- Verifies rejected assessments are not persisted.
- Uses fictional applicant records and a disposable PostgreSQL lab.
- Cleans up temporary cases, assessments, and consent audit events.
- Live tests remain opt-in through
  `IMMIGRATION_PG_23B_LIVE_TESTS=1`.

#### Validation

- 3 PostgreSQL concurrency tests passed.
- 10 consecutive successful runs: 30 passing test executions.
- Full regression suite: **581 passed, 40 skipped, 2 warnings**.
- No application code or database schema changes.

#### Security and limitations

Manager-backed assessment persistence continues to use authenticated
PostgreSQL tenant identity and row-level security.

The consent-withdrawal audit workflow still relies on the legacy
`app.tenant_id` transaction setting. Sprint 24E explicitly supplies
this setting in its privileged test transaction to exercise the
existing audit trigger.

These tests validate database-level concurrency behavior. They do
not establish complete end-to-end HTTP concurrency coverage or
production readiness.

#### Merge

- Pull request: https://github.com/lightninglife/immigration-assessment-agent/pull/84
- Merge commit: `c4fe1a1`.
- Merged: December 22, 2026.

## Sprint 24F — Opt-in Local Ollama Integration

**Status:** Completed and merged (PR #86).

Sprint 24F introduces an opt-in local AI inference pilot using Ollama and Qwen3.

### Implementation

- Added `LocalOllamaProvider` using the local Ollama HTTP API (`127.0.0.1:11434`).
- Added support for `IMMIGRATION_AI_PROVIDER=local_ollama`.
- Preserved `local_safe` as the default provider.
- Restricted AI inputs to structured, privacy-bounded assessment payloads.
- Kept external AI inference disabled.
- Added structured response validation and controlled HTTP 503 failure handling.
- Preserved deterministic CEC and FSW screening explanations.
- Kept professional-review creation deterministic, without invoking Ollama inside PostgreSQL transactions.
- Replaced model-generated summaries and follow-up questions with deterministic professional-facing text to prevent unsupported immigration claims.

### Verification

- Local Ollama inference tested successfully with `qwen3:8b`.
- Focused provider and workflow regression tests passed.
- Full regression suite: **518 passed, 111 skipped**, with two dependency deprecation warnings.
- No database migrations or additional paid services required.

### Limitations

This is a local AI connectivity and structured-output pilot, not a production-ready AI-authored immigration explanation system. User-visible screening narratives remain deterministic and require licensed professional review.

**Merged:** PR #86 — https://github.com/lightninglife/immigration-assessment-agent/pull/86

---

### Sprint 24G: Local browser workspace MVP

Start FastAPI locally with:
`uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`

Open http://127.0.0.1:8000/workspace-ui

Features:
- Professional sign-in and sign-out.
- Fictional case creation and listing.
- CEC/FSW assessment execution and history.
- Professional-review draft creation and retrieval.

Limitations:
- Local development only; not production-ready.
- Fictional applicant data only.
- Existing SQLite authentication and tenant restrictions apply.
- Browser tokens remain in JavaScript memory.
- No PostgreSQL or Ollama dependency.
- Screening requires licensed professional review.
- No full questionnaire or review transition UI yet.

Browser tests:
`python -m pytest tests/test_browser_ui.py -q`
