"""Privacy-preserving assessment evidence; no applicant PII or raw scores logged."""
import hashlib
import json
from datetime import datetime, timezone
from .models import ApplicantProfile


def build_audit(profile: ApplicantProfile, ruleset: str, as_of, findings: list, evidence: dict) -> dict:
    # Hash deterministic screening inputs, not names or direct applicant identifiers.
    payload = profile.model_dump(mode='json', exclude={'applicant_id', 'country_of_citizenship', 'date_of_birth'})
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {
        'ruleset': ruleset, 'evaluated_as_of': as_of.isoformat(),
        'generated_at_utc': datetime.now(timezone.utc).isoformat(),
        'input_fingerprint_sha256': digest,
        'criterion_statuses': {f.criterion:f.status for f in findings},
        'evidence': evidence,
        'persistence': 'response_only_not_stored',
    }
