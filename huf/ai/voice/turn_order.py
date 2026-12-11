"""Keep persisted realtime voice turns in the order they were spoken.

The provider transcribes the user's audio asynchronously, so the user's
``input_audio_transcription.completed`` event can arrive after the agent has
already started (or even finished) answering. Persisting turns in arrival
order then stores the agent's reply above the question it answers.

``TurnOrderer`` is pure (no frappe, no network): feed it provider events and it
returns the ``(role, text)`` turns that are ready to persist, holding agent
turns back while an earlier user utterance is still waiting for its
transcript.
"""

from __future__ import annotations

import json

AGENT_DONE_EVENTS = (
	"response.output_audio_transcript.done",
	"response.audio_transcript.done",
)
USER_DONE_EVENT = "conversation.item.input_audio_transcription.completed"
USER_FAILED_EVENT = "conversation.item.input_audio_transcription.failed"
USER_COMMITTED_EVENT = "input_audio_buffer.committed"


class TurnOrderer:
	def __init__(self) -> None:
		self._pending_user: list[str] = []  # committed user item ids awaiting a transcript
		# agent turns held behind the user turns that were pending when their response began
		self._held: list[tuple[str, str, frozenset]] = []
		self._blockers: dict[str, frozenset] = {}  # response_id -> user items pending at response.created

	def feed(self, raw_frame: str) -> list[tuple[str, str]]:
		"""Return the turns now ready to persist, in spoken order."""
		try:
			event = json.loads(raw_frame)
		except (TypeError, ValueError):
			return []
		if not isinstance(event, dict):
			return []
		kind = event.get("type")
		if kind == USER_COMMITTED_EVENT:
			item_id = event.get("item_id")
			if item_id and item_id not in self._pending_user:
				self._pending_user.append(item_id)
			return []
		if kind == "response.created":
			response_id = (event.get("response") or {}).get("id")
			if response_id:
				self._blockers[response_id] = frozenset(self._pending_user)
			return []
		if kind == USER_DONE_EVENT:
			ready = [("user", event.get("transcript", ""))]
			self._resolve(event.get("item_id"))
			return ready + self._release()
		if kind == USER_FAILED_EVENT:
			self._resolve(event.get("item_id"))
			return self._release()
		if kind in AGENT_DONE_EVENTS:
			blockers = self._blockers.pop(event.get("response_id"), None)
			if blockers is None:  # no response.created seen: wait for everything pending
				blockers = frozenset(self._pending_user)
			if blockers & set(self._pending_user) or self._held:
				self._held.append(("agent", event.get("transcript", ""), blockers))
				return []
			return [("agent", event.get("transcript", ""))]
		return []

	def flush(self) -> list[tuple[str, str]]:
		"""Hang-up: release anything still held (its user transcript never came)."""
		self._pending_user.clear()
		return self._release()

	def _resolve(self, item_id: str | None) -> None:
		if item_id in self._pending_user:
			self._pending_user.remove(item_id)
		elif self._pending_user:
			# Provider omitted/changed the id: resolve the oldest pending turn.
			self._pending_user.pop(0)

	def _release(self) -> list[tuple[str, str]]:
		out = []
		while self._held and not (self._held[0][2] & set(self._pending_user)):
			role, text, _ = self._held.pop(0)
			out.append((role, text))
		return out
