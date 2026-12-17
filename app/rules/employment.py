"""CEC hours accounting using calendar-day pro-rata weekly hours.

Conservative screening: overlapping jobs capped at 30 total hours per week;
uncertain jobs never credited; calendar time and hours both required.
"""
from datetime import date, timedelta
from ..models import WorkExperience
from .noc import verify_noc


def evaluate_jobs(jobs: list[WorkExperience], as_of: date) -> tuple[str, list[int], list[dict], float]:
    window_start = as_of - timedelta(days=365*3)
    daily_hours: dict[date, float] = {}
    eligible_teers: list[int] = []
    evidence: list[dict] = []
    uncertainty = False
    for i, job in enumerate(jobs):
        noc = verify_noc(job.noc_code)
        reasons = []
        if noc.status != 'met':
            reasons.append(noc.reason)
        if job.country.strip().lower() not in ('canada', 'ca'):
            reasons.append('Work outside Canada.')
        for field in ('paid','authorized','physically_in_canada','canadian_employer','noc_duties_match'):
            if getattr(job, field) is not True:
                reasons.append(f'{field} must be confirmed true.')
        if job.full_time_student is not False:
            reasons.append('Full-time student work is excluded or status is unknown.')
        if job.self_employed is not False:
            reasons.append('Self-employment excluded or requires physician-policy review.')
        if job.start_date is None or job.hours_per_week is None or job.hours_per_week <= 0:
            reasons.append('Start date and positive weekly hours required.')
        if job.start_date and job.start_date > as_of:
            reasons.append('Future employment cannot be credited.')
        if job.end_date and job.end_date > as_of:
            reasons.append('Future end date requires review; do not credit projected work.')
        if reasons:
            uncertainty = True
            evidence.append({'job_index':i,'noc':job.noc_code,'credited':False,'reasons':reasons})
            continue
        start = max(job.start_date, window_start)
        end = min(job.end_date or as_of, as_of)
        if end <= start:
            evidence.append({'job_index':i,'noc':job.noc_code,'credited':False,'reasons':['No time within three-year window.']})
            continue
        eligible_teers.append(noc.teer)
        hours_per_day = job.hours_per_week / 7
        d = start
        while d < end:
            daily_hours[d] = min(30/7, daily_hours.get(d, 0) + hours_per_day)
            d += timedelta(days=1)
        evidence.append({'job_index':i,'noc':job.noc_code,'teer':noc.teer,'credited':True,
                         'start':start.isoformat(),'end_exclusive':end.isoformat(),
                         'weekly_hours':job.hours_per_week})
    hours = round(sum(daily_hours.values()), 2)
    # Calendar-day pro-rating is an approximation; do not claim final legal eligibility.
    if hours >= 1560 and len(daily_hours) >= 365:
        return 'met', sorted(set(eligible_teers)), evidence, hours
    if uncertainty:
        return 'needs_review', sorted(set(eligible_teers)), evidence, hours
    return 'not_met', sorted(set(eligible_teers)), evidence, hours
