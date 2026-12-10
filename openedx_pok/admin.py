"""
Admin settings for POK certificate integration.
"""
import logging

from django.contrib import admin, messages
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    BackfillIssuanceClaim,
    CertificateBackfillJob,
    CertificateBackfillResult,
    CertificateTemplate,
    PokCertificate,
)

logger = logging.getLogger(__name__)


@admin.register(PokCertificate)
class CertificatePokApiAdmin(admin.ModelAdmin):
    """Admin interface for PokCertificate model."""

    list_display = [
        'user_id',
        'username',
        'course_id',
        'state',
        'view_url',
        "page",
        'created',
        'modified',
    ]
    list_select_related = ('user',)
    search_fields = [
        'user__id',
        'course_id',
        'pok_certificate_id',
        'view_url',
        'title',
        "page",
        'receiver_email',
        'receiver_name',
    ]
    list_filter = [
        'state',
        "page",
        'emitter',
        'emission_type',
        'created',
        'modified',
    ]
    readonly_fields = ['created', 'modified']

    @admin.display(ordering='user__username', description='Username')
    def username(self, obj):
        """Display the certificate user's username."""
        return obj.user.username


@admin.register(CertificateTemplate)
class CourseTemplateAdmin(admin.ModelAdmin):
    """Admin interface for CertificateTemplate model."""

    list_display = ['course', 'template_id', 'emission_type', 'page_id', 'created', 'modified']
    search_fields = ['course__id', 'template_id']
    readonly_fields = ['created', 'modified']


@admin.register(CertificateBackfillJob)
class CertificateBackfillJobAdmin(admin.ModelAdmin):
    """Submit backfills and inspect their persisted progress."""

    fieldsets = ((None, {
        'description': 'Leave all selectors empty to select all downloadable certificates.',
        'fields': ('certificate_id', 'course_id', 'user_id', 'dry_run', 'status', 'total', 'processed',
                   'issued', 'would_issue', 'skipped', 'failed', 'results_link', 'report', 'created', 'modified'),
    }),)
    list_display = (
        'id', 'status', 'dry_run', 'total', 'processed', 'issued', 'would_issue', 'skipped', 'failed', 'created',
    )
    readonly_fields = (
        'status', 'total', 'processed', 'issued', 'would_issue', 'skipped', 'failed', 'results_link', 'report',
        'created', 'modified',
    )
    list_filter = ('status', 'dry_run')

    @admin.display(description='Certificate results')
    def results_link(self, obj):
        """Link to the paginated per-certificate outcomes."""
        if not obj.pk:
            return '-'
        url = reverse('admin:openedx_pok_certificatebackfillresult_changelist')
        return format_html('<a href="{}?job__id__exact={}">View results</a>', url, obj.pk)

    def get_readonly_fields(self, request, obj=None):
        """Prevent changes to the scope after a job has been submitted."""
        fields = super().get_readonly_fields(request, obj)
        return fields + ('certificate_id', 'course_id', 'user_id', 'dry_run') if obj else fields

    def has_delete_permission(self, request, obj=None):
        """Keep job records available while workers may still use them."""
        return False

    def save_model(self, request, obj, form, change):
        """Queue new jobs after their database transaction commits."""
        super().save_model(request, obj, form, change)
        if not change:
            def enqueue():
                try:
                    from .tasks import run_certificate_backfill  # pylint: disable=import-outside-toplevel
                    run_certificate_backfill.delay(obj.pk)
                except Exception:  # pylint: disable=broad-exception-caught
                    logger.exception('Could not queue backfill job %s', obj.pk)
                    CertificateBackfillJob.objects.filter(pk=obj.pk).update(
                        status='failed', report='Could not queue the job; see server logs.'
                    )
            transaction.on_commit(enqueue)
            messages.info(request, 'Backfill job submitted. Refresh its page to see progress.')


@admin.register(CertificateBackfillResult)
class CertificateBackfillResultAdmin(admin.ModelAdmin):
    """Browse the per-certificate results of a backfill job."""

    list_display = ('job', 'certificate_id', 'user_id', 'course_id', 'outcome', 'detail')
    list_filter = ('job', 'outcome')
    readonly_fields = ('job', 'certificate_id', 'user_id', 'course_id', 'outcome', 'detail')
    list_select_related = ('job',)

    def has_add_permission(self, request):
        """Results are produced only by the worker."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Keep job results for review."""
        return False


@admin.register(BackfillIssuanceClaim)
class BackfillIssuanceClaimAdmin(admin.ModelAdmin):
    """Inspect issuance claims and release them after reconciliation with POK."""

    list_display = ('id', 'user', 'course_id', 'created')
    list_select_related = ('user',)
    readonly_fields = ('user', 'course_id', 'created')

    def has_add_permission(self, request):
        """Claims are created only by backfill processing."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Limit manual claim release to superusers."""
        return request.user.is_superuser
