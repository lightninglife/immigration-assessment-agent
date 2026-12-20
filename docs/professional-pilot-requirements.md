# Professional Pilot Requirements — Sprint 22A

Status: Draft for professional validation
Environment: Local development only
Data classification: Fictional applicant data only

## 1. Purpose

Define a limited Canadian immigration assessment pilot for licensed
immigration professionals.

The application assists with information gathering, preliminary
CEC/FSW screening, evidence organization, and professional review.

It does not provide immigration advice, make final eligibility
determinations, submit applications, or replace professional judgment.

## 2. Intended users

- Tenant administrator: manages professional workspace access.
- Authorized professional: manages assigned applicant cases.
- Reviewer: examines assessment results and records review decisions.

Professional licensing and identity verification are requirements
for future real-world onboarding, not capabilities currently verified
by this prototype.

## 3. Pilot workflow and acceptance criteria

### P1 — Professional access

- Users authenticate before accessing saved applicant cases.
- Case access respects tenant boundaries and authorized assignments.
- Unauthorized and cross-tenant requests are rejected.
- Role permissions are verified by automated tests.

### P2 — Applicant intake

- A professional can create a fictional applicant case.
- The applicant profile is validated against a defined schema.
- Missing information can be identified through adaptive questions.
- Incomplete profiles are not represented as fully assessed.

### P3 — Preliminary assessment

- A professional can request preliminary CEC/FSW screening.
- Results distinguish supported findings from missing information.
- Assessment results retain sufficient context for review.
- Results are not presented as final legal eligibility decisions.

### P4 — Evidence and documents

- Authorized users can record evidence and document metadata.
- Evidence remains associated with the correct applicant case.
- Missing or unverified documents are distinguishable from verified
  supporting information.
- Access restrictions apply to document-related operations.

### P5 — Professional review

- An authorized reviewer can examine a saved assessment.
- Review status follows explicit permitted transitions.
- Review actions are attributable and auditable.
- Rejected or unreviewed assessments cannot be represented as
  professionally approved.
- Review workflows are evaluated against the PostgreSQL pilot
  implementation rather than assumed to exist in SQLite.

### P6 — Professional output

- A professional can obtain an understandable assessment summary.
- Outputs identify missing information and relevant limitations.
- Any AI-generated explanation is clearly a draft requiring review.
- Reports must not imply government approval or guaranteed outcomes.

### P7 — Security and data lifecycle

- Tenant isolation and authorization are regression-tested.
- Case deletion requires explicit authorized confirmation.
- Retention previews do not automatically delete cases.
- Security-relevant operations have appropriate audit records.
- Real applicant data remains prohibited pending formal readiness
  assessment and required safeguards.

### P8 — End-to-end fictional pilot

A documented test scenario must demonstrate:

1. Professional authentication.
2. Fictional applicant case creation.
3. Intake and preliminary assessment.
4. Evidence/document recording.
5. Authorized professional review.
6. Assessment output and audit verification.

The scenario must identify which operations use SQLite and which
require the opt-in PostgreSQL pilot. It must not imply that the
two backends form a single integrated production workflow.

## 4. Current implementation boundaries

- Default SQLite workspace supports case management, assessments,
  evidence, documents, reports, and retention operations.
- The opt-in PostgreSQL pilot provides professional review
  transitions, review queues, and related audit functionality.
- The public intake and assessment endpoints are preliminary
  screening tools, not professional legal determinations.
- External paid AI inference remains disabled.
- Production deployment remains intentionally blocked.

## 5. Outstanding requirements before real applicant data

- Validate requirements and screening behavior with licensed
  Canadian immigration professionals.
- Establish appropriate professional oversight and accountability.
- Review applicable privacy, consent, retention, and data-handling
  obligations with qualified specialists.
- Complete threat modeling, authentication/security hardening,
  encryption and secrets-management review.
- Establish backup, recovery, deletion, incident-response, and
  operational monitoring procedures.
- Define official-source provenance, rule versioning, and an
  immigration-policy update process.
- Verify deployment architecture and conduct security testing.
- Obtain explicit authorization for any real-data pilot.

## 6. Sprint 22 acceptance criteria

Sprint 22A is complete when:

- This requirements specification is committed and reviewed.
- Existing capabilities and backend boundaries are documented.
- Pilot acceptance criteria are explicit and testable.
- Real-data and production-readiness limitations remain clear.
- The complete regression suite passes.

Subsequent Sprint 22 milestones will implement and verify gaps
incrementally using fictional applicant data.
