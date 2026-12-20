"""Document workflow summary; not an immigration eligibility determination."""

DOCUMENT_STATUSES = (
    'missing',
    'requested',
    'submitted',
    'verified',
    'rejected',
)


def summarize_document_readiness(documents):
    """Summarize registered document metadata without inferring eligibility."""
    counts = {status: 0 for status in DOCUMENT_STATUSES}

    for document in documents:
        status = document['status']
        if status not in counts:
            raise ValueError(f'Unknown document status: {status}')
        counts[status] += 1

    total = sum(counts.values())
    outstanding = total - counts['verified']

    return {
        'total_documents': total,
        'status_counts': counts,
        'verified_documents': counts['verified'],
        'outstanding_documents': outstanding,
        'readiness_status': (
            'not_assessed' if total == 0
            else 'all_registered_verified' if outstanding == 0
            else 'action_required'
        ),
        'notice': (
            'This summary reflects registered document metadata only. '
            'Verified documents do not establish immigration eligibility, '
            'satisfy specific assessment criteria automatically, or constitute '
            'professional approval.'
        ),
    }
