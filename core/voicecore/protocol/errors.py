"""Protocol error codes and exception."""

from __future__ import annotations

from typing import Any

ERRORS: dict[str, dict[str, Any]] = {
    "AUTH_FAILED": {"retryable": False, "description": "Authentication failed."},
    "PROTOCOL_MISMATCH": {"retryable": False, "description": "Unsupported protocol version."},
    "INVALID_MESSAGE": {"retryable": False, "description": "Malformed or unexpected message."},
    "AUDIO_DEVICE_LOST": {"retryable": True, "description": "Audio device was lost."},
    "ASR_UNAVAILABLE": {"retryable": True, "description": "ASR backend is not available."},
    "ASR_TIMEOUT": {"retryable": True, "description": "ASR backend timed out."},
    "NETWORK_ERROR": {"retryable": True, "description": "Cloud provider error."},
    "INJECTION_FAILED": {"retryable": True, "description": "Text injection failed."},
    "TARGET_SENSITIVE": {"retryable": False, "description": "Target field is sensitive or protected."},
    "CANCELLED": {"retryable": False, "description": "Cancelled by user."},
    "RATE_LIMITED": {"retryable": True, "description": "Provider rate limit reached."},
}


class ProtocolError(ValueError):
    """Raised when a protocol message is invalid."""

    def __init__(self, message: str, code: str = "INVALID_MESSAGE") -> None:
        super().__init__(message)
        self.code = code
