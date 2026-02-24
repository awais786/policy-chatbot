"""
Domain validation & widget session-token utilities.

Flow:
  1. POST /widget/init/  — client sends ``client_id`` (public, non-secret).
     Server validates the client_id + Origin domain and returns a
     short-lived **widget session token** (HMAC-signed, no DB round-trip).
  2. All subsequent requests carry only the token in the
     ``X-Widget-Token`` header.  No secrets are ever exposed to the browser.
"""

import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Optional
from urllib.parse import urlparse

from django.conf import settings

from apps.core.models import Organization, Website

logger = logging.getLogger(__name__)

# Token lifetime — 24 hours (seconds)
WIDGET_TOKEN_TTL = int(getattr(settings, "WIDGET_TOKEN_TTL", 86400))


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class DomainValidationError(Exception):
    """Raised when the requesting domain is not allowed."""


class InvalidClientIdError(Exception):
    """Raised when the client_id is invalid or the org is inactive."""


class InvalidWidgetTokenError(Exception):
    """Raised when a widget session token is missing, expired, or tampered."""


# ---------------------------------------------------------------------------
# Domain helpers
# ---------------------------------------------------------------------------

def extract_domain(request) -> Optional[str]:
    """Extract hostname from the Origin or Referer header."""
    origin = request.META.get("HTTP_ORIGIN") or request.META.get("HTTP_REFERER")
    if not origin:
        return None
    return urlparse(origin).hostname


def validate_client_id(client_id: str) -> Organization:
    """Look up an active organization by its ``client_id``."""
    try:
        return Organization.objects.get(client_id=client_id, is_active=True)
    except Organization.DoesNotExist:
        raise InvalidClientIdError("Invalid or inactive client ID.")


def validate_domain(request, organization: Organization) -> Optional[str]:
    """
    Ensure the requesting domain is registered for *organization*.
    Skipped in DEBUG mode for easy local testing.
    """
    domain = extract_domain(request)
    #
    if getattr(settings, "DEBUG", False):
        logger.debug("DEBUG mode – skipping domain validation (domain=%s)", domain)
        return domain

    if not domain:
        raise DomainValidationError(
            "Could not determine the requesting domain. "
            "Ensure the request includes an Origin or Referer header."
        )

    is_allowed = Website.objects.filter(
        organization__name=organization,
        domain__iexact=domain,
        is_active=True,
    ).exists()

    if not is_allowed:
        logger.warning(
            "Domain %s is not registered for organization %s",
            domain,
            organization.slug,
        )
        raise DomainValidationError(
            f"Domain '{domain}' is not authorized for this organization."
        )

    return domain


def validate_widget_request(request, client_id: str) -> Organization:
    """Full init-time validation: client_id + domain.  Returns the org."""
    organization = validate_client_id(client_id)
    validate_domain(request, organization)
    return organization


# ---------------------------------------------------------------------------
# Widget session token (HMAC-signed, stateless)
# ---------------------------------------------------------------------------

def _get_signing_key() -> bytes:
    """Derive a signing key from Django's SECRET_KEY."""
    return hashlib.sha256(
        f"widget-token:{settings.SECRET_KEY}".encode()
    ).digest()


def create_widget_token(organization: Organization) -> str:
    """
    Create a short-lived HMAC-signed token that encodes the org ID
    and an expiry timestamp.  No database storage required.

    Token format (base64-safe JSON):
        payload.signature
    """
    payload = {
        "org_id": str(organization.id),
        "exp": int(time.time()) + WIDGET_TOKEN_TTL,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode()
    sig = hmac.new(_get_signing_key(), payload_bytes, hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(payload_bytes).decode().rstrip("=") + "." + sig
    return token


def verify_widget_token(token: str) -> Organization:
    """
    Verify an HMAC-signed widget token and return the Organization.

    Raises ``InvalidWidgetTokenError`` on any problem (expired, tampered,
    org deleted / deactivated, etc.).
    """
    if not token or "." not in token:
        raise InvalidWidgetTokenError("Malformed widget token.")

    payload_b64, sig = token.rsplit(".", 1)

    # Re-pad base64
    padding = 4 - len(payload_b64) % 4
    if padding != 4:
        payload_b64 += "=" * padding

    try:
        payload_bytes = base64.urlsafe_b64decode(payload_b64)
    except Exception:
        raise InvalidWidgetTokenError("Malformed widget token.")

    # Verify signature
    expected_sig = hmac.new(
        _get_signing_key(), payload_bytes, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise InvalidWidgetTokenError("Invalid widget token signature.")

    try:
        payload = json.loads(payload_bytes)
    except json.JSONDecodeError:
        raise InvalidWidgetTokenError("Malformed widget token payload.")

    # Check expiry
    if time.time() > payload.get("exp", 0):
        raise InvalidWidgetTokenError("Widget token has expired. Please reinitialize.")

    # Resolve organisation
    org_id = payload.get("org_id")
    try:
        return Organization.objects.get(id=org_id, is_active=True)
    except Organization.DoesNotExist:
        raise InvalidWidgetTokenError("Organization not found or inactive.")










