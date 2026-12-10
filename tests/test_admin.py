"""Tests for certificate administration."""

import pytest
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory

from openedx_pok.admin import CertificatePokApiAdmin
from openedx_pok.models import PokCertificate


@pytest.mark.django_db
def test_certificate_admin_search(test_user):
    """Search by user ID and certificate fields without invalid lookups."""
    certificate = PokCertificate.objects.create(
        user=test_user, course_id="course-v1:test+Test+2023", pok_certificate_id="cert-xyz"
    )
    model_admin = CertificatePokApiAdmin(PokCertificate, AdminSite())
    for term in (str(test_user.pk), "cert-xyz", "no-match"):
        results, _ = model_admin.get_search_results(None, PokCertificate.objects.all(), term)
        assert list(results) == ([] if term == "no-match" else [certificate])


@pytest.mark.django_db
def test_certificate_changelist_loads_users(test_user, django_assert_num_queries):
    """Rendering usernames does not add a query for each certificate."""
    PokCertificate.objects.create(user=test_user, course_id="course-one")
    PokCertificate.objects.create(user=test_user, course_id="course-two")
    model_admin = CertificatePokApiAdmin(PokCertificate, AdminSite())
    request = RequestFactory().get('/')
    request.user = test_user
    changelist = model_admin.get_changelist_instance(request)

    with django_assert_num_queries(1):
        assert [model_admin.username(obj) for obj in changelist.queryset] == [
            test_user.username, test_user.username
        ]
