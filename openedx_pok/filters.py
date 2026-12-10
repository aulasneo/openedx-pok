"""POK certificate filter implementations."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.http import HttpResponse
from django.template.loader import render_to_string
from opaque_keys.edx.keys import CourseKey

try:  # pragma: no cover - Open edX will provide these imports
    from openedx.core.lib.courses import get_course_by_id
except ImportError:  # pragma: no cover
    def get_course_by_id(*_args, **_kwargs):
        """Raise ImportError when openedx.core.lib.courses is not available."""
        raise ImportError("openedx.core.lib.courses is required to use openedx_pok.filters")


try:  # pragma: no cover - Open edX runtime dependency
    from openedx.core.djangoapps.waffle_utils import CourseWaffleFlag
except ImportError:  # pragma: no cover
    class CourseWaffleFlag:  # type: ignore[too-few-public-methods]
        """Fallback flag that always disables the feature."""

        def __init__(self, *_args, **_kwargs):
            """Initialize the fallback flag as disabled."""
            self._enabled = False

        def is_enabled(self, *_args, **_kwargs):
            """Return False as the feature is disabled."""
            return False


try:  # pragma: no cover - optional dependency
    from organizations import api as organizations_api
except ImportError:  # pragma: no cover
    class _OrganizationsAPI:  # type: ignore[too-few-public-methods]
        @staticmethod
        def get_course_organizations(*_args, **_kwargs):
            return []

    organizations_api = _OrganizationsAPI()


try:  # pragma: no cover - optional dependency
    from openedx_filters import PipelineStep
    from openedx_filters.learning.filters import CertificateCreationRequested, CertificateRenderStarted
except ImportError:  # pragma: no cover
    class PipelineStep:  # type: ignore[too-few-public-methods]
        """Fallback pipeline step used when openedx-filters is unavailable."""

    class CertificateRenderStarted:  # type: ignore[too-few-public-methods]
        class RenderCustomResponse(Exception):
            """Fallback exception for custom responses."""

    class CertificateCreationRequested:  # type: ignore[too-few-public-methods]
        class PreventCertificateCreation(Exception):
            """Fallback exception for creation prevention."""


from .client import PokApiClient
from .models import CertificateTemplate, PokCertificate
from .utils import normalize_certificate_state

logger = logging.getLogger(__name__)

# .. toggle_name: module_pok.enable
# .. toggle_implementation: CourseWaffleFlag
# .. toggle_description: Enables use of the module_pok plugin for Open edX.
# .. toggle_default: False
# .. toggle_use_cases: opt_in
# .. toggle_creation_date: 2024-04-03
# .. toggle_expiration_date: 2025-08-12
# .. toggle_will_remain_in_codebase: True
# .. toggle_tickets: none
# .. toggle_status: supported
ENABLE_POK_COURSE_FLAG = CourseWaffleFlag('module_pok.enable', __name__)


def is_pok_enabled(course_key: Optional[CourseKey] = None) -> bool:
    """
    Return True if the POK module is enabled for the given course.
    """
    return ENABLE_POK_COURSE_FLAG.is_enabled(course_key)


# === Helper Functions ===

def _required_url_setting(name):
    """Read a public URL setting or identify the missing configuration explicitly."""
    value = getattr(settings, name, None)
    normalized = value.strip().rstrip('/') if isinstance(value, str) else ""
    if not normalized:
        raise ValueError(f"[POK] {name} must be configured with a nonempty public URL.")
    return normalized


def _get_signatory_data(course_cert_data: Dict[str, Any]) -> Dict[str, str]:
    """
    Extract signatory information (name, title, organization) from the course certificate data.
    """
    signatory = course_cert_data.get("signatories", [{}])[0]
    return {
        "signatory_name": signatory.get("name", ""),
        "signatory_title": signatory.get("title", ""),
        "signatory_organization": signatory.get("organization", "")
    }


def _get_custom_params(course_key: CourseKey) -> Dict[str, str]:
    """
    Build a dictionary with custom parameters to send to the POK API.

    Includes platform name and signatory info.
    """
    course = get_course_by_id(course_key)
    cert_data = course.certificates.get("certificates")[0]
    params = {
        "platform": getattr(settings, 'PLATFORM_NAME', ""),
        **_get_signatory_data(cert_data),
    }
    return params


def _get_org_name(course_key: CourseKey) -> str:
    """
    Return the organization name for the course.

    Uses either display_organization or the organizations API fallback.
    """
    course = get_course_by_id(course_key)
    if course.display_organization:
        return course.display_organization

    organizations = organizations_api.get_course_organizations(course_key=course_key)
    if organizations:
        return organizations[0].get('name', organizations[0].get('short_name'))
    return ""


def update_certificate_from_response(pok_certificate, content, *, client, course_title, organization, user):
    """
    Update a PokCertificate with POK response data.

    Async creation responses can contain only ``id`` and ``state``. Preserve usable
    local metadata in that case instead of overwriting non-null fields with None.
    """
    credential = content.get("credential", {})
    receiver = content.get("receiver", {})
    user_profile = getattr(user, "profile", None)
    user_name = getattr(user_profile, "name", "") or getattr(user, "username", "")

    pok_certificate.pok_certificate_id = content.get("id")
    pok_certificate.state = normalize_certificate_state(content.get("state"))
    pok_certificate.view_url = content.get("viewUrl")
    pok_certificate.emission_type = (
        credential.get("emissionType") or
        pok_certificate.emission_type or
        client.emission_type or
        "pok"
    )
    pok_certificate.emission_date = credential.get("emissionDate")
    pok_certificate.title = credential.get("title") or course_title
    pok_certificate.emitter = credential.get("emitter") or organization
    pok_certificate.tags = credential.get("tags", [])
    pok_certificate.receiver_email = receiver.get("email") or getattr(user, "email", "")
    pok_certificate.receiver_name = user_name


def build_social_links(
    view_url: str,
    image_content: str,
    course_title: str,
    platform_name: str,
    twitter_account: Optional[str] = None,
) -> Dict[str, str]:
    """
    Build social share links using the certificate view_url and image_content.
    """
    tweet_text = f"¡Obtuve mi certificado '{course_title}' en {platform_name}! {image_content}"
    if twitter_account:
        handle = twitter_account.lstrip("@")
        tweet_text = f"{tweet_text} via @{handle}"

    return {
        'facebook': f"https://www.facebook.com/sharer/sharer.php?u={quote(view_url)}",
        'linkedin': f"https://www.linkedin.com/sharing/share-offsite/?url={quote(view_url)}",
        'twitter': f"https://twitter.com/intent/tweet?text={quote(tweet_text)}",
        'image_content': image_content
    }

# === Certificate Creation Filter ===


class CertificateCreatedFilter(PipelineStep):
    """
    Triggered when a certificate is issued.

    Handles generation and storage of a POK certificate.
    """

    def run_filter(self, **kwargs):
        """
        Handle the full process of creating a POK certificate.

        - Checks if certificate already exists.
        - If not, requests one via POK API.
        - Stores metadata returned by the API into the PokCertificate model.
        """
        if not is_pok_enabled(kwargs.get("course_key")):
            logger.info(
                "[POK] POK module is not enabled for this course, skipping certificate creation.",
            )
            return kwargs

        user = kwargs.get("user")
        course_key = kwargs.get("course_key")
        grade = kwargs.get("grade")
        mode = kwargs.get("mode")

        if not user or not course_key:
            raise CertificateCreationRequested.PreventCertificateCreation(
                "[POK] Missing required context to create certificate.")

        course_id = str(course_key)
        custom_params = _get_custom_params(course_key)
        if grade is not None:
            try:
                grade_value = getattr(grade, "percent", grade)
                custom_params["grade"] = str(round(float(grade_value) * 100))
            except (TypeError, ValueError):
                logger.warning("[POK] Could not normalize certificate grade=%r", grade)

        try:
            pok_certificate, _ = PokCertificate.objects.get_or_create(user_id=user.id, course_id=course_id)

            if pok_certificate.pok_certificate_id:
                logger.info(f"[POK] Certificate already exists for user={user.id}, course={course_id}")
                return kwargs

            course = get_course_by_id(course_key)
            course_cert_data = course.certificates.get("certificates")[0]
            course_title = course_cert_data.get("course_title") or course.display_name
            organization = _get_org_name(course_key)

            try:
                template = CertificateTemplate.objects.get(course=course_key)
            except CertificateTemplate.DoesNotExist:
                template = None

            client = PokApiClient(course_id)
            response = client.request_certificate(
                user=user,
                course_key=course_id,
                mode=mode,
                organization=organization,
                course_title=course_title,
                emission_date=kwargs.get('emission_date'),
                **custom_params
            )

            if not response.get("success"):
                raise CertificateCreationRequested.PreventCertificateCreation(
                    message=f"[POK] Certificate API failed: {response.get('error')}"
                )

            content = response["content"]
            update_certificate_from_response(
                pok_certificate,
                content,
                client=client,
                course_title=course_title,
                organization=organization,
                user=user,
            )
            if template and template.page_id is not None:
                pok_certificate.page = template.page_id
            else:
                pok_certificate.page = settings.POK_PAGE_ID
            pok_certificate.save()

            logger.info(f"[POK] Certificate created for user={user.id}, course={course_id}")

        except (DatabaseError, ValueError, TypeError) as exc:
            logger.exception("[POK] Unexpected error during certificate creation: %s", exc)
            raise CertificateCreationRequested.PreventCertificateCreation(
                message=f"[POK] Unexpected error: {exc}"
            )

        return kwargs

# === Certificate Render Filter ===


class CertificateRenderFilter(PipelineStep):
    """
    Renders or previews the certificate when a user views it.
    """

    def run_filter(self, **kwargs):
        """
        Entry point for the filter.

        Render explicit Studio previews and existing POK certificates.
        """
        context = kwargs.get("context")
        custom_template = kwargs.get("custom_template")

        if context is None:
            logger.warning("[POK] Missing render context")
            return {"context": context, "custom_template": custom_template}

        course_id = context.get("course_id")
        if not course_id:
            logger.warning("[POK] Missing course_id in render context")
            return {"context": context, "custom_template": custom_template}
        course_key = CourseKey.from_string(course_id)

        if not is_pok_enabled(course_key):
            logger.info("[POK] POK module is not enabled for this course, skipping certificate rendering.")
            return {"context": context, "custom_template": custom_template}

        user_id = context.get("accomplishment_user_id")

        if not user_id or not course_id:
            logger.warning("[POK] Missing user_id or course_id in render context")
            return {"context": context, "custom_template": custom_template}

        user_certificate = context.get("user_certificate")
        if user_certificate is not None and getattr(getattr(user_certificate, "_state", None), "adding", False):
            return self._render_preview(context, user_id, course_id, PokApiClient(course_id))

        if not PokCertificate.objects.filter(
            user_id=user_id, course_id=course_id, pok_certificate_id__isnull=False
        ).exclude(pok_certificate_id="").exists():
            return {"context": context, "custom_template": custom_template}

        return self._render_issued_certificate(context, user_id, course_id, PokApiClient(course_id))

    def _render_preview(self, context, user_id, course_id, client):
        """
        Render a certificate preview using the POK API.

        This is shown for the explicit Studio certificate preview.
        """
        try:
            authoring_url = _required_url_setting("COURSE_AUTHORING_MICROFRONTEND_URL")
            User = get_user_model()
            user = User.objects.get(id=user_id)
            course_key = CourseKey.from_string(course_id)
            custom_params = _get_custom_params(course_key)
            course_title = context.get("certificate_data", {}).get("course_title")
            if not course_title:
                course_title = context.get("accomplishment_copy_course_name")

            response = client.get_template_preview(
                user=user,
                organization=_get_org_name(course_key),
                course_title=course_title,
                **custom_params
            )

            if not response.get("success"):
                error_msg = f"[POK] Preview API failed: {response.get('error')}"
                logger.error(error_msg)
                raise ValueError(error_msg)

            preview_url = response["preview_url"]

            html = render_to_string("openedx_pok/certificate_preview.html", {
                "document_title": "Certificate Preview",
                "preview_url": preview_url,
                "user_id": user_id,
                "course_id": course_id,
                "authoring_microfrontend_url": f"{authoring_url}/course/{course_id}/certificates",
                "logo_src": context.get("logo_src", "")
            })

            raise CertificateRenderStarted.RenderCustomResponse(
                "Rendering certificate preview",
                HttpResponse(html, content_type="text/html; charset=utf-8", status=200)
            )

        except CertificateRenderStarted.RenderCustomResponse as r:
            raise r
        except (DatabaseError, ValueError, TypeError, KeyError, AttributeError) as e:
            logger.exception(f"[POK] Error rendering preview: {str(e)}")
            self._render_error_page(context, str(e), course_id, user_id)

    def _render_issued_certificate(self, context, user_id, course_id, client):
        """
        Determine the current certificate state and route rendering accordingly.

        Supports 'emitted' and 'processing' states, or shows an error if no cert is found.
        """
        try:
            certificate = PokCertificate.objects.filter(user_id=user_id, course_id=course_id).first()
            if not certificate:
                raise ValueError("No certificate record found")

            state = normalize_certificate_state(certificate.state)
            if state == "emitted":
                return self._render_emitted_certificate(context, certificate, user_id, client)
            elif state == "processing":
                return self._render_processing_certificate(context, certificate, client)
            else:
                return self._render_error_page(context, "Invalid certificate state", course_id, user_id)

        except CertificateRenderStarted.RenderCustomResponse as r:
            raise r
        except (DatabaseError, ValueError, TypeError, KeyError, AttributeError) as e:
            logger.exception("[POK] Error rendering issued certificate: %s", str(e))
            return self._render_error_page(context, str(e), course_id, user_id)

    def _render_emitted_certificate(self, context, certificate, user_id, client):
        """
        Render the final issued certificate with full image and metadata.

        Uses decrypted data from the POK API.
        """
        try:
            authoring_url = _required_url_setting("COURSE_AUTHORING_MICROFRONTEND_URL")
            lms_base_url = _required_url_setting("LMS_ROOT_URL")
            response = client.get_credential_details(certificate.pok_certificate_id, decrypted=True)
            if not response.get("success"):
                raise Exception(f"Failed to fetch credential details: {response.get('error')}")

            image_content = response["content"].get("location")
            if not image_content:
                raise Exception("Missing certificate image URL")

            social_links = build_social_links(
                view_url=certificate.view_url,
                course_title=certificate.title,
                platform_name=getattr(settings, 'PLATFORM_NAME', ''),
                twitter_account=getattr(settings, 'PLATFORM_TWITTER_ACCOUNT', None),
                image_content=image_content
            )

            html = render_to_string("openedx_pok/certificate_pok.html", {
                "document_title": context.get("document_title", "Certificate"),
                "logo_src": context.get("logo_src", ""),
                "accomplishment_copy_name": context.get("accomplishment_copy_name", "Student"),
                "image_content": image_content,
                "certificate_url": certificate.view_url,
                "authoring_microfrontend_url": f"{authoring_url}/course/{certificate.course_id}/certificates",
                "social_links": social_links,
                "user_id": user_id,
                "course_id": certificate.course_id,
                "lms_base_url": lms_base_url,
            })

            raise CertificateRenderStarted.RenderCustomResponse(
                "Rendering emitted certificate",
                HttpResponse(html, content_type="text/html; charset=utf-8", status=200)
            )

        except CertificateRenderStarted.RenderCustomResponse as r:
            raise r
        except (DatabaseError, ValueError, TypeError, KeyError, AttributeError) as e:
            logger.error("[POK] Failed to render emitted certificate: %s", str(e))
            self._render_error_page(context, str(e), certificate.course_id, certificate.user_id)

    def _render_processing_certificate(self, context, certificate, client):
        """
        Render a 'processing' status page for certificates that haven't been emitted yet.

        Also updates certificate metadata if the POK API returns new details.
        """
        try:
            response = client.get_credential_details(certificate.pok_certificate_id)
            content = response.get("content", {})
            if content:
                update_certificate_from_response(
                    certificate,
                    content,
                    client=client,
                    course_title=certificate.title,
                    organization=certificate.emitter,
                    user=certificate.user,
                )
            else:
                certificate.state = "processing"
            certificate.save()

            html = render_to_string("openedx_pok/certificate_processing.html", {
                "document_title": context.get("document_title", "Certificate in process"),
                "course_id": certificate.course_id,
                "user_id": certificate.user_id
            })

            raise CertificateRenderStarted.RenderCustomResponse(
                "Rendering processing certificate",
                HttpResponse(html, content_type="text/html; charset=utf-8", status=200)
            )

        except CertificateRenderStarted.RenderCustomResponse as r:
            raise r
        except (DatabaseError, ValueError, TypeError, KeyError, AttributeError) as e:
            logger.exception("[POK] Failed to render processing certificate: %s", str(e))
            self._render_error_page(context, str(e), certificate.course_id, certificate.user_id)

    def _render_error_page(self, context, error_message, course_id, user_id):
        """
        Render a generic error page with a user-friendly message when rendering fails.
        """
        html = render_to_string("openedx_pok/certificate_error.html", {
            "document_title": context.get("document_title", "Error"),
            "error_message": error_message,
            "course_id": course_id,
            "user_id": user_id
        })

        raise CertificateRenderStarted.RenderCustomResponse(
            f"Rendering error page: {error_message}",
            HttpResponse(html, content_type="text/html; charset=utf-8", status=500)
        )
