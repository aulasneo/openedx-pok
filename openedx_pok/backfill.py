"""Backfill POK certificates from issued Open edX certificates."""
import logging

from django.db import connection

from .filters import CertificateCreatedFilter, is_pok_enabled
from .models import BackfillIssuanceClaim, PokCertificate

logger = logging.getLogger(__name__)


def certificates(*, certificate_id=None, course_id=None, user_id=None):
    """Select issued certificates, optionally restricted to one scope."""
    # The LMS model is available only in the host platform, not in standalone tests.
    # pylint: disable=import-error,import-outside-toplevel
    from lms.djangoapps.certificates.models import GeneratedCertificate

    # pylint: enable=import-error,import-outside-toplevel

    queryset = GeneratedCertificate.objects.filter(status='downloadable').select_related('user').order_by('pk')
    if certificate_id is not None:
        return queryset.filter(pk=certificate_id)
    if course_id is not None:
        return queryset.filter(course_id=course_id)
    if user_id is not None:
        return queryset.filter(user_id=user_id)
    return queryset


def process_certificate(certificate, dry_run=False):
    """Return the outcome and a human-readable explanation for one certificate."""
    course_key = certificate.course_id
    if not is_pok_enabled(course_key):
        return 'skipped', 'POK is disabled for this course'
    existing = PokCertificate.objects.filter(user_id=certificate.user_id, course_id=str(course_key)).first()
    if existing and existing.pok_certificate_id:
        return 'skipped', 'POK certificate already exists'
    if BackfillIssuanceClaim.objects.filter(user_id=certificate.user_id, course_id=str(course_key)).exists():
        raise RuntimeError('Previous backfill attempt requires reconciliation with POK before retrying')
    if dry_run:
        return 'would_issue', 'eligible for issuance'
    if not connection.get_autocommit():
        raise RuntimeError('Backfill issuance requires autocommit to persist the claim before contacting POK')
    _, claimed = BackfillIssuanceClaim.objects.get_or_create(user_id=certificate.user_id, course_id=str(course_key))
    if not claimed:
        raise RuntimeError('Another backfill attempt is in progress or requires reconciliation with POK')
    CertificateCreatedFilter(filter_type=None, running_pipeline=None).run_filter(
        user=certificate.user, course_key=course_key, grade=certificate.grade, mode=certificate.mode,
        emission_date=certificate.created_date,
    )
    issued = PokCertificate.objects.filter(user_id=certificate.user_id, course_id=str(course_key)).first()
    if not issued or not issued.pok_certificate_id:
        raise RuntimeError('POK creation returned without a certificate ID')
    return 'issued', 'POK certificate requested'


def run_backfill(queryset, *, dry_run=False, report=None):
    """Process each certificate independently and report outcomes."""
    counts = {'issued': 0, 'would_issue': 0, 'skipped': 0, 'failed': 0}
    for certificate in queryset.iterator():
        try:
            outcome, detail = process_certificate(certificate, dry_run=dry_run)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.exception('Backfill failed for certificate %s', certificate.pk)
            outcome, detail = 'failed', str(exc)
        counts[outcome] += 1
        if report:
            report(certificate, outcome, detail, counts)
    return counts
