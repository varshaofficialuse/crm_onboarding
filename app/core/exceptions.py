from typing import Any


class AppException(Exception):
    status_code = 400
    error_code = "APP_ERROR"

    def __init__(
        self, message: str, details: dict[str, Any] | None = None, error_code: str | None = None
    ):
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.error_code = error_code or self.error_code


class NotFoundError(AppException):
    status_code = 404
    error_code = "NOT_FOUND"


class ConflictError(AppException):
    status_code = 409
    error_code = "CONFLICT"


class ValidationError(AppException):
    status_code = 422
    error_code = "VALIDATION_ERROR"


class ValidationFailedError(AppException):
    status_code = 422
    error_code = "VALIDATION_FAILED"


class RateLimitExceededError(AppException):
    status_code = 429
    error_code = "RATE_LIMIT_EXCEEDED"


class StorageError(AppException):
    status_code = 500
    error_code = "STORAGE_ERROR"


class ParserError(AppException):
    status_code = 422
    error_code = "PARSER_ERROR"


class DuplicateError(AppException):
    status_code = 409
    error_code = "DUPLICATE_DETECTED"


class InvalidTransitionError(AppException):
    status_code = 422
    error_code = "INVALID_STATUS_TRANSITION"
