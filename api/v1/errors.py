"""Domain errors raised by the repository/service layers.

Repositories and services must not depend on FastAPI. They raise these plain
exceptions; app-level handlers (see api.main) map them to HTTP responses,
keeping the data and domain layers transport-agnostic and unit-testable without
a web stack.
"""

from __future__ import annotations


class BadRequestError(Exception):
    """The caller sent a malformed or invalid request. Mapped to HTTP 400."""


class AuthenticationError(Exception):
    """Credentials or authentication token are missing, expired, or invalid. Mapped to HTTP 401."""


class ForbiddenError(Exception):
    """The authenticated caller lacks permission for the requested action. Mapped to HTTP 403."""


class EntityNotFoundError(Exception):
    """A requested row does not exist. Mapped to HTTP 404."""


class ConflictError(Exception):
    """A write that clashes with data already stored. Mapped to HTTP 409."""


class PayloadTooLargeError(Exception):
    """An uploaded payload exceeded the configured size limit. Mapped to HTTP 413."""


class ValidationError(Exception):
    """Domain or semantic validation failed for the supplied payload. Mapped to HTTP 422."""


class TooManyRequestsError(Exception):
    """The caller exceeded the rate limit for this endpoint. Mapped to HTTP 429."""

    def __init__(
        self,
        message: str = "Too many requests. Please try again later.",
        retry_after: int = 60,
    ) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))
