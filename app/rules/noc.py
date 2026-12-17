"""Small explicitly reviewed NOC 2021 registry; unknown codes require review.

Never infer that a five-digit code exists solely from its second digit.
Extend using an official, versioned NOC dataset before production.
"""
from dataclasses import dataclass

NOC_VERSION = 'NOC-2021-v1-reviewed-subset'
# Reviewed sample occupations; intentionally NOT a complete official NOC registry.
KNOWN = {
    '21231': (1, 'Software engineers and designers'),
    '21232': (1, 'Software developers and programmers'),
    '22221': (2, 'User support technicians'),
    '21222': (1, 'Information systems specialists'),
    '41200': (1, 'University professors and lecturers'),
}

@dataclass(frozen=True)
class NOCResult:
    status: str
    teer: int | None
    reason: str


def verify_noc(code: str | None) -> NOCResult:
    if not code:
        return NOCResult('needs_review', None, 'NOC code missing.')
    if code not in KNOWN:
        return NOCResult('needs_review', None, f'NOC {code} not in the reviewed subset; verify code, TEER and duties against official NOC 2021.')
    teer, title = KNOWN[code]
    if teer > 3:
        return NOCResult('not_met', teer, f'{title} is not TEER 0–3.')
    return NOCResult('met', teer, f'NOC {code}: {title}; TEER {teer}. Duties still require independent verification.')
