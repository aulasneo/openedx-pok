"""
Database models for openedx_pok.
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.keys import CourseKey

User = get_user_model()


class PokCertificate(TimeStampedModel):
    """
    Model for storing POK certificate data.

    .. no_pii:
    """

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
    )
    course_id = models.CharField(
        max_length=255,
        help_text="Course ID associated with the certificate",
        blank=False,
        null=False
    )
    pok_certificate_id = models.CharField(
        max_length=255,
        help_text="Certificate ID in the Open edX platform",
        blank=True,
        null=True
    )
    state = models.CharField(
        max_length=50,
        help_text="State of the POK certificate (e.g., 'emitted')",
        blank=True,
        null=True
    )
    view_url = models.URLField(
        max_length=255,
        help_text="URL to view the POK certificate",
        blank=True,
        null=True
    )
    emission_date = models.DateTimeField(
        help_text="Date when the certificate was emitted",
        blank=True,
        null=True
    )
    emission_type = models.CharField(
        max_length=50,
        help_text="Type of emission (e.g., 'pok')",
        blank=True,
        default="pok"
    )
    custom_parameters = models.JSONField(
        help_text="Custom parameters associated with the certificate",
        blank=True,
        null=True,)

    title = models.CharField(
        max_length=255,
        help_text="Title of the POK certificate",
        blank=True,
        null=True
    )
    emitter = models.CharField(
        max_length=255,
        help_text="Emitter of the POK certificate",
        blank=True,
        null=True
    )
    tags = models.JSONField(
        help_text="Tags associated with the certificate",
        blank=True,
        null=True,
        default=list
    )
    page = models.CharField(
        max_length=255,
        help_text="Page ID associated with the template",
        blank=True,
        null=True
    )
    receiver_email = models.EmailField(
        max_length=255,
        help_text="Email of the certificate receiver",
        blank=True,
        null=True
    )
    receiver_name = models.CharField(
        max_length=255,
        help_text="Name of the certificate receiver",
        blank=True,
        null=True
    )

    class Meta:
        """Meta options for PokCertificate model."""

        unique_together = ('user_id', 'course_id')

    def __str__(self):
        """
        Get a string representation of this model instance.
        """
        return f'POK Certificate for user {self.user_id} in course {self.course_id}'


class CertificateTemplate(TimeStampedModel):
    """
    Model for linking a course with a template.

    .. no_pii:
    """

    course = models.OneToOneField(
        "course_overviews.CourseOverview",
        on_delete=models.CASCADE,
        help_text="Course ID associated with the template",
    )
    template_id = models.CharField(
        max_length=300,
        help_text="Template ID associated with the course",
        blank=False,
        null=False
    )

    emission_type = models.CharField(
        max_length=50,
        help_text="Type of emission (blockchain or pok)",
        blank=True,
        null=True,
        default="pok",
        choices=[
            ('pok', 'POK'),
            ('blockchain', 'Blockchain')
        ]
    )

    page_id = models.CharField(
        max_length=255,
        help_text="Page ID associated with the template",
        blank=True,
        null=True
    )

    def __str__(self):
        """
        Get a string representation of this model instance.
        """
        return f'Template {self.template_id} for course {self.course_id}'


class CertificateBackfillJob(TimeStampedModel):
    """
    A background request to backfill issued Open edX certificates.

    The selector and report can contain user IDs; failure details may also
    contain personal data returned by external services.

    .. pii: User identifiers and potentially personal data in failure details.
    .. pii_types: id, other
    .. pii_retirement: consumer_api
    """

    certificate_id = models.PositiveBigIntegerField(null=True, blank=True, help_text='Open edX certificate ID')
    course_id = models.CharField(max_length=255, blank=True, help_text='Open edX course key')
    user_id = models.PositiveBigIntegerField(null=True, blank=True, help_text='Open edX user ID')
    dry_run = models.BooleanField(default=True)
    status = models.CharField(max_length=32, default='queued')
    total = models.PositiveIntegerField(default=0)
    processed = models.PositiveIntegerField(default=0)
    issued = models.PositiveIntegerField(default=0)
    would_issue = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    report = models.TextField(blank=True)

    def clean(self):
        """Allow at most one selector and require a valid course key."""
        super().clean()
        if sum(bool(value) for value in (self.certificate_id, self.course_id, self.user_id)) > 1:
            raise ValidationError('Specify at most one certificate ID, course ID, or user ID.')
        if self.course_id:
            try:
                CourseKey.from_string(self.course_id)
            except Exception as exc:
                raise ValidationError({'course_id': 'Enter a valid Open edX course key.'}) from exc

    def __str__(self):
        """Identify the job and its current status."""
        return f'Backfill job {self.pk} ({self.status})'


class CertificateBackfillResult(models.Model):
    """
    A single certificate's outcome in a backfill job.

    .. pii: User identifiers and potentially personal data in failure details.
    .. pii_types: id, other
    .. pii_retirement: consumer_api
    """

    job = models.ForeignKey(CertificateBackfillJob, on_delete=models.CASCADE, related_name='results')
    certificate_id = models.PositiveBigIntegerField()
    user_id = models.PositiveBigIntegerField()
    course_id = models.CharField(max_length=255)
    outcome = models.CharField(max_length=20)
    detail = models.TextField(blank=True)


class BackfillIssuanceClaim(models.Model):
    """
    Persistent claim preventing repeated backfill requests for a learner and course.

    .. pii: User identifier associated with an issuance attempt.
    .. pii_types: id
    .. pii_retirement: consumer_api
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    course_id = models.CharField(max_length=255)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Only one backfill request may be claimed per learner and course."""

        unique_together = ('user', 'course_id')
