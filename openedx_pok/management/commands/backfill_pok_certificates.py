"""Backfill POK certificates for existing Open edX certificates."""
from django.core.management.base import BaseCommand, CommandError
from opaque_keys.edx.keys import CourseKey

from openedx_pok.backfill import certificates, run_backfill


class Command(BaseCommand):
    """Issue POK certificates for a selected certificate, course or user."""

    help = 'Backfill POK certificates from downloadable Open edX certificates.'

    def add_arguments(self, parser):
        selectors = parser.add_mutually_exclusive_group()
        selectors.add_argument('--certificate-id', type=int, help='Open edX GeneratedCertificate primary key')
        selectors.add_argument('--course-id', help='Open edX course key')
        selectors.add_argument('--user-id', type=int, help='Open edX user primary key')
        parser.add_argument('--dry-run', action='store_true', help='Show what would happen without issuing')

    def handle(self, *args, **options):
        course_id = options['course_id']
        if course_id:
            try:
                course_id = CourseKey.from_string(course_id)
            except Exception as exc:
                raise CommandError(f'Invalid course key: {exc}') from exc
        try:
            queryset = certificates(certificate_id=options['certificate_id'], course_id=course_id,
                                    user_id=options['user_id'])
        except ImportError as exc:
            raise CommandError('This command must run in the Open edX LMS environment') from exc

        def report(cert, outcome, detail, _counts):
            self.stdout.write(f'{cert.pk} user={cert.user_id} course={cert.course_id}: {outcome}: {detail}')
        counts = run_backfill(queryset, dry_run=options['dry_run'], report=report)
        self.stdout.write(' '.join(f'{key}={value}' for key, value in counts.items()))
        if counts['failed']:
            raise CommandError('Some certificates failed; see output and logs.')
