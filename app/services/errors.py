"""Domain errors mapped to HTTP status codes by the API layer."""

from __future__ import annotations


class DomainError(ValueError):
    """A business rule violation with a stable machine-readable code."""

    def __init__(self, code: str, message: str, http_status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


class NotFoundError(DomainError):
    def __init__(self, code: str, message: str):
        super().__init__(code, message, http_status=404)


class ConflictError(DomainError):
    def __init__(self, code: str, message: str):
        super().__init__(code, message, http_status=409)
