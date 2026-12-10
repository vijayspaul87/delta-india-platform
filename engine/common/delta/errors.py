from __future__ import annotations

from typing import Any


class DeltaError(Exception):
    pass


class ForbiddenEndpointError(DeltaError):
    """The call is never allowed from this platform (e.g. withdrawals)."""


class TradePermissionError(DeltaError):
    """A state-changing call was attempted without trade credentials."""


class AuthRequiredError(DeltaError):
    pass


class DeltaAPIError(DeltaError):
    def __init__(self, status: int, error: Any, path: str) -> None:
        self.status = status
        self.error = error
        self.path = path
        code = error.get("code") if isinstance(error, dict) else error
        super().__init__(f"Delta API error {status} on {path}: {code}")


class RateLimitedError(DeltaAPIError):
    pass
