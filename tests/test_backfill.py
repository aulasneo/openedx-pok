"""Tests for certificate backfill selection and processing."""
import sys
from datetime import datetime, timezone
from importlib import import_module
from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from opaque_keys.edx.keys import CourseKey

import openedx_pok
from openedx_pok import backfill
from openedx_pok.management.commands import backfill_pok_certificates as command
from openedx_pok.models import CertificateBackfillJob, CertificateBackfillResult, PokCertificate


@pytest.mark.django_db
def test_process_certificate_dry_run_and_existing(monkeypatch, test_user):
    """A dry run does not issue, and existing certificates are skipped."""
    cert = SimpleNamespace(user=test_user, user_id=test_user.pk,
                           course_id=CourseKey.from_string('course-v1:test+Test+2023'), grade='0.9', mode='honor',
                           created_date=datetime(2020, 1, 2, tzinfo=timezone.utc))
    monkeypatch.setattr(backfill, 'is_pok_enabled', lambda _: True)
    issue = Mock()
    monkeypatch.setattr(backfill, 'CertificateCreatedFilter', issue)
    assert backfill.process_certificate(cert, dry_run=True)[0] == 'would_issue'
    issue.assert_not_called()
    PokCertificate.objects.create(user=test_user, course_id=str(cert.course_id), pok_certificate_id='existing')
    assert backfill.process_certificate(cert)[0] == 'skipped'
    issue.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_process_certificate_issues(monkeypatch, test_user):
    """Pass certificate data to the creation filter and verify the resulting record."""
    cert = SimpleNamespace(user=test_user, user_id=test_user.pk,
                           course_id=CourseKey.from_string('course-v1:test+Test+2023'), grade='0.9', mode='honor',
                           created_date=datetime(2020, 1, 2, tzinfo=timezone.utc))
    monkeypatch.setattr(backfill, 'is_pok_enabled', lambda _: True)

    def create(**kwargs):
        PokCertificate.objects.create(user=kwargs['user'], course_id=str(kwargs['course_key']), pok_certificate_id='ok')
    step = Mock(run_filter=Mock(side_effect=create))
    monkeypatch.setattr(backfill, 'CertificateCreatedFilter', Mock(return_value=step))
    assert backfill.process_certificate(cert)[0] == 'issued'
    assert step.run_filter.call_args.kwargs['grade'] == '0.9'
    assert step.run_filter.call_args.kwargs['emission_date'] == cert.created_date


@pytest.mark.django_db(transaction=True)
def test_uncertain_request_is_not_retried(monkeypatch, test_user):
    """An error after a remote request leaves a durable claim that blocks retries."""
    cert = SimpleNamespace(user=test_user, user_id=test_user.pk,
                           course_id=CourseKey.from_string('course-v1:test+Test+2023'), grade='0.9', mode='honor',
                           created_date=datetime(2020, 1, 2, tzinfo=timezone.utc))
    monkeypatch.setattr(backfill, 'is_pok_enabled', lambda _: True)
    step = Mock(run_filter=Mock(side_effect=RuntimeError('response lost')))
    monkeypatch.setattr(backfill, 'CertificateCreatedFilter', Mock(return_value=step))
    with pytest.raises(RuntimeError, match='response lost'):
        backfill.process_certificate(cert)
    with pytest.raises(RuntimeError, match='reconciliation'):
        backfill.process_certificate(cert)
    assert step.run_filter.call_count == 1


def test_command_selection_and_dry_run(monkeypatch):
    """The command forwards its selector and dry-run option to the shared service."""
    select = Mock(return_value=[])
    run = Mock(return_value={'issued': 0, 'would_issue': 0, 'skipped': 0, 'failed': 0})
    monkeypatch.setattr(command, 'certificates', select)
    monkeypatch.setattr(command, 'run_backfill', run)
    call_command('backfill_pok_certificates', '--user-id', '42', '--dry-run', stdout=StringIO())
    assert select.call_args.kwargs['user_id'] == 42
    assert run.call_args.kwargs['dry_run'] is True


@pytest.mark.django_db
def test_job_requires_one_selector():
    """An empty scope selects all, but multiple selectors are rejected."""
    CertificateBackfillJob().full_clean()
    with pytest.raises(ValidationError):
        CertificateBackfillJob(user_id=1, certificate_id=2).full_clean()


def test_command_without_selector(monkeypatch):
    """No selector requests the full set, including for dry runs."""
    select = Mock(return_value=[])
    run = Mock(return_value={'issued': 0, 'would_issue': 0, 'skipped': 0, 'failed': 0})
    monkeypatch.setattr(command, 'certificates', select)
    monkeypatch.setattr(command, 'run_backfill', run)
    call_command('backfill_pok_certificates', '--dry-run', stdout=StringIO())
    assert select.call_args.kwargs == {'certificate_id': None, 'course_id': None, 'user_id': None}
    assert run.call_args.kwargs['dry_run'] is True


@pytest.mark.django_db
def test_background_job_records_progress(monkeypatch):
    """Persist dry-run results and avoid executing a claimed job twice."""
    def shared_task(func):
        func.run = func
        return func

    monkeypatch.setitem(sys.modules, 'celery', SimpleNamespace(shared_task=shared_task))
    # Record both import caches so monkeypatch restores their original state.
    monkeypatch.setitem(sys.modules, 'openedx_pok.tasks', None)
    monkeypatch.setattr(openedx_pok, 'tasks', None, raising=False)
    del sys.modules['openedx_pok.tasks']
    tasks = import_module('openedx_pok.tasks')
    job = CertificateBackfillJob.objects.create(user_id=42, dry_run=True)
    cert = SimpleNamespace(pk=5, user_id=42, course_id='course-v1:test+Test+2023')
    queryset = Mock()
    queryset.count.return_value = 1
    monkeypatch.setattr(tasks, 'certificates', lambda **kwargs: queryset)

    def run(_queryset, *, dry_run, report):
        assert dry_run
        report(cert, 'would_issue', 'eligible', {'issued': 0, 'would_issue': 1, 'skipped': 0, 'failed': 0})
    monkeypatch.setattr(tasks, 'run_backfill', run)
    tasks.run_certificate_backfill.run(job.pk)
    job.refresh_from_db()
    assert (job.status, job.total, job.processed, job.would_issue) == ('completed', 1, 1, 1)
    result = CertificateBackfillResult.objects.get(job=job)
    assert (result.certificate_id, result.user_id, result.outcome) == (5, 42, 'would_issue')
    tasks.run_certificate_backfill.run(job.pk)
    job.refresh_from_db()
    assert job.processed == 1
