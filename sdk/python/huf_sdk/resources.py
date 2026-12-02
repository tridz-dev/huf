"""Resource namespaces. Each class is written once against a tiny `call` seam and
exists in a sync and an async flavour."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

from . import models as m
from ._core import seg, to_model
from .errors import HufStreamError
from .streaming import FAILURE_TYPES, StreamEvent


def _payload(agent_id: str, input: str, conversation_id: str | None, stream: bool) -> dict:
    body: dict[str, Any] = {"agent_id": agent_id, "input": input, "stream": stream}
    if conversation_id:
        body["conversation_id"] = conversation_id
    return body


def _raise_on_failure(ev: StreamEvent) -> None:
    if ev.type in FAILURE_TYPES:
        raise HufStreamError(str(ev.get("message") or ev.get("error") or "stream failed"))


class Agents:
    def __init__(self, c): self._c = c
    def list(self) -> m.AgentList: return to_model(m.AgentList, self._c._request("GET", "/agents"))
    def get(self, agent_id: str) -> m.Agent: return to_model(m.Agent, self._c._request("GET", f"/agents/{seg(agent_id)}"))


class Conversations:
    def __init__(self, c): self._c = c

    def list(self, agent_id: str | None = None) -> m.ConversationList:
        return to_model(m.ConversationList, self._c._request("GET", "/conversations", params={"agent_id": agent_id}))

    def create(self, agent_id: str, title: str | None = None) -> m.Conversation:
        body = {"agent_id": agent_id, **({"title": title} if title else {})}
        return to_model(m.Conversation, self._c._request("POST", "/conversations", json=body))

    def get(self, conversation_id: str) -> m.Conversation:
        return to_model(m.Conversation, self._c._request("GET", f"/conversations/{seg(conversation_id)}"))

    def messages(self, conversation_id: str) -> m.MessageList:
        return to_model(m.MessageList, self._c._request("GET", f"/conversations/{seg(conversation_id)}/messages"))


class Runs:
    def __init__(self, c): self._c = c

    def get(self, run_id: str) -> m.Run: return to_model(m.Run, self._c._request("GET", f"/runs/{seg(run_id)}"))

    def list_page(self, *, agent_id=None, status=None, since=None, limit=None, cursor=None) -> m.RunList:
        params = {"agent_id": agent_id, "status": status, "since": since, "limit": limit, "cursor": cursor}
        return to_model(m.RunList, self._c._request("GET", "/runs", params=params))

    def list(self, **filters) -> Iterator[m.Run]:
        """Iterate every matching run, following `next_cursor` transparently."""
        cursor = filters.pop("cursor", None)
        while True:
            page = self.list_page(cursor=cursor, **filters)
            yield from page.items or []
            cursor = page.next_cursor
            if not cursor:
                return

    def events(self, run_id: str, after: str | None = None) -> m.RunEventList:
        return to_model(m.RunEventList, self._c._request("GET", f"/runs/{seg(run_id)}/events", params={"after": after}))

    def stream_events(self, run_id: str, after: str | None = None) -> Iterator[StreamEvent]:
        headers = {"Last-Event-ID": after} if after else None
        yield from self._c._stream("GET", f"/runs/{seg(run_id)}/events", headers=headers)

    def cancel(self, run_id: str) -> m.Run: return to_model(m.Run, self._c._request("POST", f"/runs/{seg(run_id)}/cancel"))

    def resume(self, run_id: str, *, decision: str | None = None, approval_id: str | None = None,
               input: dict | str | None = None) -> m.Run:
        body = {k: v for k, v in {"decision": decision, "approval_id": approval_id, "input": input}.items() if v is not None}
        return to_model(m.Run, self._c._request("POST", f"/runs/{seg(run_id)}/resume", json=body))


class Responses:
    def __init__(self, c): self._c = c

    def create(self, agent_id: str, input: str, conversation_id: str | None = None) -> m.Run:
        return to_model(m.Run, self._c._request("POST", "/responses", json=_payload(agent_id, input, conversation_id, False)))

    def stream(self, agent_id: str, input: str, conversation_id: str | None = None) -> Iterator[StreamEvent]:
        for ev in self._c._stream("POST", "/responses", json=_payload(agent_id, input, conversation_id, True)):
            _raise_on_failure(ev)
            yield ev


# ---- async flavour ------------------------------------------------------------


class AsyncAgents:
    def __init__(self, c): self._c = c
    async def list(self) -> m.AgentList: return to_model(m.AgentList, await self._c._request("GET", "/agents"))
    async def get(self, agent_id: str) -> m.Agent: return to_model(m.Agent, await self._c._request("GET", f"/agents/{seg(agent_id)}"))


class AsyncConversations:
    def __init__(self, c): self._c = c

    async def list(self, agent_id: str | None = None) -> m.ConversationList:
        return to_model(m.ConversationList, await self._c._request("GET", "/conversations", params={"agent_id": agent_id}))

    async def create(self, agent_id: str, title: str | None = None) -> m.Conversation:
        body = {"agent_id": agent_id, **({"title": title} if title else {})}
        return to_model(m.Conversation, await self._c._request("POST", "/conversations", json=body))

    async def get(self, conversation_id: str) -> m.Conversation:
        return to_model(m.Conversation, await self._c._request("GET", f"/conversations/{seg(conversation_id)}"))

    async def messages(self, conversation_id: str) -> m.MessageList:
        return to_model(m.MessageList, await self._c._request("GET", f"/conversations/{seg(conversation_id)}/messages"))


class AsyncRuns:
    def __init__(self, c): self._c = c

    async def get(self, run_id: str) -> m.Run: return to_model(m.Run, await self._c._request("GET", f"/runs/{seg(run_id)}"))

    async def list_page(self, *, agent_id=None, status=None, since=None, limit=None, cursor=None) -> m.RunList:
        params = {"agent_id": agent_id, "status": status, "since": since, "limit": limit, "cursor": cursor}
        return to_model(m.RunList, await self._c._request("GET", "/runs", params=params))

    async def list(self, **filters) -> AsyncIterator[m.Run]:
        cursor = filters.pop("cursor", None)
        while True:
            page = await self.list_page(cursor=cursor, **filters)
            for run in page.items or []:
                yield run
            cursor = page.next_cursor
            if not cursor:
                return

    async def events(self, run_id: str, after: str | None = None) -> m.RunEventList:
        return to_model(m.RunEventList, await self._c._request("GET", f"/runs/{seg(run_id)}/events", params={"after": after}))

    async def stream_events(self, run_id: str, after: str | None = None) -> AsyncIterator[StreamEvent]:
        headers = {"Last-Event-ID": after} if after else None
        async for ev in self._c._stream("GET", f"/runs/{seg(run_id)}/events", headers=headers):
            yield ev

    async def cancel(self, run_id: str) -> m.Run:
        return to_model(m.Run, await self._c._request("POST", f"/runs/{seg(run_id)}/cancel"))

    async def resume(self, run_id: str, *, decision: str | None = None, approval_id: str | None = None,
                     input: dict | str | None = None) -> m.Run:
        body = {k: v for k, v in {"decision": decision, "approval_id": approval_id, "input": input}.items() if v is not None}
        return to_model(m.Run, await self._c._request("POST", f"/runs/{seg(run_id)}/resume", json=body))


class AsyncResponses:
    def __init__(self, c): self._c = c

    async def create(self, agent_id: str, input: str, conversation_id: str | None = None) -> m.Run:
        return to_model(m.Run, await self._c._request("POST", "/responses", json=_payload(agent_id, input, conversation_id, False)))

    async def stream(self, agent_id: str, input: str, conversation_id: str | None = None) -> AsyncIterator[StreamEvent]:
        async for ev in self._c._stream("POST", "/responses", json=_payload(agent_id, input, conversation_id, True)):
            _raise_on_failure(ev)
            yield ev
