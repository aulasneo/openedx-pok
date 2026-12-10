"""Celery tasks for certificate backfills."""
import logging

from celery import shared_task  # pylint: disable=import-error  # Provided by Open edX.
from django.db import transaction
from opaque_keys.edx.keys import CourseKey

from .backfill import certificates, run_backfill
from .models import CertificateBackfillJob, CertificateBackfillResult

logger = logging.getLogger(__name__)


@shared_task
def run_certificate_backfill(job_id):
    """Execute a queued backfill and persist progress after each record."""
    claimed = CertificateBackfillJob.objects.filter(pk=job_id, status='queued').update(status='running')
    if not claimed:
        return
    job = CertificateBackfillJob.objects.get(pk=job_id)
    try:
        queryset = certificates(certificate_id=job.certificate_id,
                                course_id=CourseKey.from_string(job.course_id) if job.course_id else None,
                                user_id=job.user_id)
        job.total = queryset.count()
        job.save(update_fields=['total', 'modified'])

        def report(cert, outcome, detail, counts):
            job.processed += 1
            job.issued = counts['issued']
            job.would_issue = counts['would_issue']
            job.skipped = counts['skipped']
            job.failed = counts['failed']
            with transaction.atomic():
                CertificateBackfillResult.objects.create(
                    job=job, certificate_id=cert.pk, user_id=cert.user_id, course_id=str(cert.course_id),
                    outcome=outcome, detail=detail,
                )
                job.save(update_fields=['processed', 'issued', 'would_issue', 'skipped', 'failed', 'modified'])

        run_backfill(queryset, dry_run=job.dry_run, report=report)
        job.status = 'completed' if not job.failed else 'completed_with_errors'
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.exception('Backfill job %s failed', job_id)
        job.status = 'failed'
        job.report += f'Job failed: {exc}\n'
    job.save(update_fields=['status', 'report', 'modified'])
