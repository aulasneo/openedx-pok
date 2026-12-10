"""
Admin settings for POK certificate integration.
"""
import logging

from django.contrib import admin

from .models import CertificateTemplate, PokCertificate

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
