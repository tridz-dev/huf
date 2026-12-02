"""Output rendering and the exit-code table."""

from __future__ import annotations

import json
import sys
from typing import Any

import httpx
from huf_sdk import errors as e

(
    OK,
    GENERIC,
    USAGE,
    AUTH,
    NOT_FOUND,
    VALIDATION,
    CONFLICT,
    TIMEOUT,
    RATE_LIMITED,
    RUN_FAILED,
    AWAITING_APPROVAL,
) = range(11)


class CliExit(Exception):
    def __init__(self, code: int, message: str = "", error_code: str = "cli_error"):
        super().__init__(message)
        self.code, self.message, self.error_code = code, message, error_code


def exit_code_for(exc: BaseException) -> int:
    if isinstance(exc, CliExit):
        return exc.code
    if isinstance(exc, e.RateLimitError):
        return RATE_LIMITED
    if isinstance(exc, (e.AuthenticationError, e.PermissionDeniedError)):
        return AUTH
    if isinstance(exc, e.NotFoundError):
        return NOT_FOUND
    if isinstance(exc, e.ValidationError):
        return VALIDATION
    if isinstance(exc, e.ConflictError):
        return CONFLICT
    if isinstance(exc, e.HufStreamError):
        return RUN_FAILED
    if isinstance(exc, e.HufConnectionError):
        text = str(exc).lower()
        if isinstance(exc.__cause__, httpx.TimeoutException) or "timed out" in text or "timeout" in text:
            return TIMEOUT
    return GENERIC


class Out:
    def __init__(self, json_mode: bool):
        self.json_mode = json_mode

    def data(self, obj: Any, pretty: str | None = None) -> None:
        if self.json_mode or pretty is None:
            print(json.dumps(obj, indent=None if self.json_mode else 2, default=str, sort_keys=False))
        else:
            print(pretty)

    def event(self, obj: Any) -> None:
        print(json.dumps(obj, default=str), flush=True)

    def info(self, msg: str) -> None:
        print(msg, file=sys.stderr)

    def error(self, exc: BaseException) -> None:
        if isinstance(exc, CliExit):
            payload = {"code": exc.error_code, "message": exc.message}
        elif isinstance(exc, e.HufApiError):
            payload = {
                "code": exc.code,
                "message": exc.message,
                "status": exc.status,
                "request_id": exc.request_id,
            }
        else:
            payload = {"code": "error", "message": str(exc) or exc.__class__.__name__}
        if self.json_mode:
            print(json.dumps({"error": payload}), file=sys.stderr)
        else:
            print(
                f"Error: {payload['message']}"
                + (f" (request {payload['request_id']})" if payload.get("request_id") else ""),
                file=sys.stderr,
            )


def table(rows: list[dict], cols: list[str]) -> str:
    if not rows:
        return "(none)"
    cells = [[str(r.get(c, "") if r.get(c) is not None else "") for c in cols] for r in rows]
    widths = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    fmt = lambda row: "  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip()  # noqa: E731
    return "\n".join([fmt([c.upper() for c in cols]), *(fmt(r) for r in cells)])


def dump(model: Any) -> Any:
    """Pydantic model / list of models -> plain JSON-able data."""
    if hasattr(model, "model_dump"):
        return model.model_dump(mode="json", exclude_none=True)
    return model
