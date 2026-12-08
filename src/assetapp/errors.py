"""Domain exceptions raised by the services.

The services know nothing about HTTP. Each class carries a status code and a
short ``code`` that the API and web layers read when they build a response.
"""

from __future__ import annotations

from typing import Any, ClassVar


class AppError(Exception):
    status_code: ClassVar[int] = 400
    code: ClassVar[str] = "bad_request"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class DuplicateError(AppError):
    status_code = 409
    code = "duplicate"


class InUseError(AppError):
    status_code = 409
    code = "in_use"


class VersionConflictError(AppError):
    """details: ``current_version``."""

    status_code = 409
    code = "version_conflict"


class InvalidReferenceError(AppError):
    status_code = 422
    code = "invalid_reference"


def plural(n: int, word: str) -> str:
    """``plural(1, "asset")`` is "1 asset"; ``plural(2, "asset")`` is "2 assets"."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"
