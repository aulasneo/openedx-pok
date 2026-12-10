"""
Database models for openedx_pok.
"""

from django.contrib.auth import get_user_model
from django.db import models
from model_utils.models import TimeStampedModel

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
    """A background request to backfill issued Open edX certificates."""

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
        from django.core.exceptions import ValidationError
        from opaque_keys.edx.keys import CourseKey

        super().clean()
        if sum(bool(value) for value in (self.certificate_id, self.course_id, self.user_id)) > 1:
            raise ValidationError('Specify at most one certificate ID, course ID, or user ID.')
        if self.course_id:
            try:
                CourseKey.from_string(self.course_id)
            except Exception as exc:
                raise ValidationError({'course_id': 'Enter a valid Open edX course key.'}) from exc

    def __str__(self):
        return f'Backfill job {self.pk} ({self.status})'
