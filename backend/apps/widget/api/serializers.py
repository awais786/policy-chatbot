"""
Serializers for widget API endpoints.
"""

import re

from rest_framework import serializers

_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_STRIP_TAGS_RE = re.compile(r"<[^>]+>")


def _strip_html(value: str) -> str:
    return _STRIP_TAGS_RE.sub("", value)


class WidgetInitSerializer(serializers.Serializer):
    """Validates the widget initialization request."""

    client_id = serializers.CharField(
        max_length=200,
        help_text="Organization public client ID (e.g. cl_...)",
    )


class WidgetChatSerializer(serializers.Serializer):
    """Validates widget chat messages (token is sent via header, not body)."""

    message = serializers.CharField(
        max_length=2000,
        help_text="User message",
    )
    session_id = serializers.CharField(
        max_length=128,
        required=False,
        help_text="Session ID for conversation continuity",
    )
    include_sources = serializers.BooleanField(
        default=True,
        help_text="Include source documents in response",
    )

    def validate_message(self, value: str) -> str:
        value = _strip_html(value).strip()
        if not value:
            raise serializers.ValidationError("Message cannot be empty.")
        return value

    def validate_session_id(self, value: str) -> str:
        if value and not _SESSION_ID_RE.match(value):
            raise serializers.ValidationError(
                "session_id must contain only alphanumeric characters, hyphens, and underscores."
            )
        return value



