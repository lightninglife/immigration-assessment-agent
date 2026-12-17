# Canadian Immigration Assessment Agent — Sprint 1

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
# immigration-assessment-agent
