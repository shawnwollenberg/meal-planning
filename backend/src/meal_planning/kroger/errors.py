"""Typed errors for the Kroger adapter."""

from __future__ import annotations

from typing import Any


class KrogerError(Exception):
    """Base class for Kroger adapter failures."""


class KrogerConfigError(KrogerError):
    """Missing or invalid configuration."""


class KrogerAuthError(KrogerError):
    """OAuth / token failures."""


class KrogerAPIError(KrogerError):
    """Non-success HTTP response from Kroger (excluding auth-specific handling)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response_body: Any = None,
        endpoint: str | None = None,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body
        self.endpoint = endpoint
        self.retry_after = retry_after

    def diagnostic(self) -> dict[str, Any]:
        return {
            "message": str(self),
            "status_code": self.status_code,
            "endpoint": self.endpoint,
            "retry_after": self.retry_after,
            "response_body": self.response_body,
        }


class KrogerRateLimitError(KrogerAPIError):
    """HTTP 429 from Kroger."""
