"""
Widget API views.

Endpoints:
  POST /widget/init/   — validate client_id + domain → return session token + config
  POST /widget/chat/   — validate session token → proxy to existing chat API
"""

import json
import logging

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.chatbot.api.views import chat_with_documents
from apps.widget.api.serializers import WidgetChatSerializer, WidgetInitSerializer
from apps.widget.services import (
    DomainValidationError,
    InvalidClientIdError,
    InvalidWidgetTokenError,
    create_widget_token,
    validate_widget_request,
    verify_widget_token,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default widget configuration
# ---------------------------------------------------------------------------

_DEFAULT_WIDGET_CONFIG = {
    "theme": "light",
    "primary_color": "#c0392b",
    "header_gradient": ["#c0392b", "#e74c3c"],
    "welcome_message": "Hi 👋 How can I help you today?",
    "placeholder": "Type your message…",
    "branding_text": "Powered by PolicyBot",
    "position": "bottom-right",
    "quick_actions": [],
}


def _get_widget_config(organization) -> dict:
    """Merge organization.settings.widget overrides with defaults."""
    org_widget_settings = (organization.settings or {}).get("widget", {})
    config = {**_DEFAULT_WIDGET_CONFIG, **org_widget_settings}
    config["organization_name"] = organization.name
    return config


class WidgetRateThrottle(AnonRateThrottle):
    """Separate rate limit for widget endpoints."""
    rate = "300/hour"


# ---------------------------------------------------------------------------
# POST /widget/init/
# ---------------------------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([WidgetRateThrottle])
def widget_init(request):
    """
    Validate the client_id + requesting domain.

    On success returns:
      - ``token``  — short-lived session token (HMAC-signed, 24 h).
                     The frontend must send this as ``X-Widget-Token``
                     on all subsequent requests.
      - ``config`` — widget look-and-feel settings.

    The ``client_id`` is a public, non-secret identifier — safe to
    embed in frontend code.  It is NOT the secret ``api_key``.
    """
    serializer = WidgetInitSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    client_id = serializer.validated_data["client_id"]

    try:
        organization = validate_widget_request(request, client_id)
    except (InvalidClientIdError, DomainValidationError) as exc:
        return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)

    token = create_widget_token(organization)
    config = _get_widget_config(organization)

    return Response(
        {"status": "ok", "token": token, "config": config},
        status=status.HTTP_200_OK,
    )


# ---------------------------------------------------------------------------
# POST /widget/chat/
# ---------------------------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([WidgetRateThrottle])
def widget_chat(request):
    """
    Accept a chat message via the embedded widget.

    Authentication is done via the ``X-Widget-Token`` header (returned
    by ``/widget/init/``).  The request is then forwarded to the
    existing ``/api/v1/chat/`` view so all RAG logic stays in one place.
    """
    # --- validate token ---------------------------------------------------
    token = request.META.get("HTTP_X_WIDGET_TOKEN", "")
    if not token:
        return Response(
            {"error": "Missing X-Widget-Token header. Call /widget/init/ first."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        organization = verify_widget_token(token)
    except InvalidWidgetTokenError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)

    # --- light input validation -------------------------------------------
    serializer = WidgetChatSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    # --- forward to the existing chat view --------------------------------
    # Set organization on the underlying Django request so the middleware
    # attribute is available when chat_with_documents re-wraps it.
    django_request = request._request  # noqa: SLF001
    django_request.organization = organization

    # Inject organization_id into the request body so _get_organization_id()
    # resolves it from data (its first check).  We write the JSON body
    # directly to the raw request so DRF re-parses it correctly.
    body = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
    body["organization_id"] = str(organization.id)
    body.setdefault("session_id", serializer.validated_data.get("session_id", ""))
    body.setdefault("include_sources", True)
    django_request._body = json.dumps(body).encode("utf-8")  # noqa: SLF001
    django_request.content_type = "application/json"

    return chat_with_documents(django_request)
