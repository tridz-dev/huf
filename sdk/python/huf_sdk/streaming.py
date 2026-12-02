"""Server-Sent Events parsing into typed events (sync + async)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class StreamEvent:
    """One decoded SSE event. `type` comes from the payload (falling back to `event:`)."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    id: str | None = None

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


TERMINAL_TYPES = {"response.completed", "response.failed", "run.completed", "run.failed"}
FAILURE_TYPES = {"response.failed", "run.failed"}


class _Decoder:
    def __init__(self) -> None:
        self.data: list[str] = []
        self.event: str | None = None
        self.id: str | None = None

    def feed(self, line: str) -> StreamEvent | None:
        if line == "":
            return self._flush()
        if line.startswith(":"):
            return None
        name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if name == "data":
            self.data.append(value)
        elif name == "event":
            self.event = value
        elif name == "id":
            self.id = value
        return None

    def _flush(self) -> StreamEvent | None:
        data, event, eid = "\n".join(self.data), self.event, self.id
        self.data, self.event, self.id = [], None, None
        if not data or data == "[DONE]":
            return None
        try:
            payload = json.loads(data)
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return StreamEvent(type=str(payload.get("type") or event or "message"), data=payload, id=eid)


def parse_sse(lines: Iterable[str]) -> Iterator[StreamEvent]:
    dec = _Decoder()
    for line in lines:
        ev = dec.feed(line.rstrip("\r\n"))
        if ev:
            yield ev
    ev = dec.feed("")  # flush trailing block without blank line
    if ev:
        yield ev


async def aparse_sse(lines: AsyncIterable[str]) -> AsyncIterator[StreamEvent]:
    dec = _Decoder()
    async for line in lines:
        ev = dec.feed(line.rstrip("\r\n"))
        if ev:
            yield ev
    ev = dec.feed("")
    if ev:
        yield ev
