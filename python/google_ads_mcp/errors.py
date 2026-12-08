"""Application error model matching the Cloudflare Worker error contract."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Structured domain or upstream error surfaced cleanly to MCP clients."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.details is not None:
            payload["details"] = self.details
        return payload


def error_message(error: BaseException) -> str:
    """Return a clean string message for any exception."""
    text = str(error).strip()
    return text or "Erro desconhecido"
