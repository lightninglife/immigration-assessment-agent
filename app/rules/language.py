"""CEC minimum CLB/NCLC threshold screening using IRCC published conversion tables.

TEF Canada requires legacy/equivalence scores (not new /699 scores).
Each test is assessed separately; scores from different tests are never combined.
"""
from datetime import date
from calendar import monthrange
from ..models import LanguageTest

SKILLS = ('listening', 'reading', 'writing', 'speaking')
# Skill order: listening, reading, writing, speaking.
THRESHOLDS = {
    'IELTS_GENERAL': {5:(5,4,5,5), 7:(6,6,6,6)},
    'CELPIP_GENERAL': {5:(5,5,5,5), 7:(7,7,7,7)},
    'PTE_CORE': {5:(39,42,51,51), 7:(60,60,69,68)},
    'TEF_CANADA': {5:(181,151,226,226), 7:(249,207,310,310)},
    'TCF_CANADA': {5:(369,375,6,6), 7:(458,453,10,10)},
}


def two_year_anniversary(d: date) -> date:
    year = d.year + 2
    return date(year, d.month, min(d.day, monthrange(year, d.month)[1]))


def check_language(tests: list[LanguageTest], clb: int, as_of: date) -> tuple[str, str, list[dict]]:
    evidence = []
    uncertain = False
    any_valid = False
    for i, t in enumerate(tests):
        valid = t.test_date <= as_of < two_year_anniversary(t.test_date)
        row = {'test_index': i, 'type': t.test_type, 'date': t.test_date.isoformat(), 'valid': valid}
        if not valid:
            row['decision'] = 'expired_or_future'
        elif t.test_type == 'TEF_CANADA' and t.tef_score_scale != 'legacy_equivalence':
            row['decision'] = 'requires_legacy_equivalence_scores'
            uncertain = True
        else:
            any_valid = True
            limits = THRESHOLDS[t.test_type][clb]
            scores = tuple(getattr(t, s) for s in SKILLS)
            passed = all(a >= b for a, b in zip(scores, limits))
            row.update({'decision': 'met' if passed else 'not_met', 'required_scores': dict(zip(SKILLS, limits))})
            if passed:
                evidence.append(row)
                return 'met', f'One valid {t.test_type} test meets CLB/NCLC {clb} in all four abilities.', evidence
        evidence.append(row)
    if uncertain:
        return 'needs_review', 'TEF Canada requires confirmed legacy-equivalence scores before screening.', evidence
    if not tests:
        return 'needs_review', 'No language results supplied.', evidence
    return 'not_met', f'No valid supported test demonstrates CLB/NCLC {clb} in all four abilities.', evidence
