"""Value objects for turns handed to a connector.

``BrainTurnRequest`` is deliberately separate from ``SubscriptionTurnRequest``: that type is closed
and may never carry a system prompt or knowledge, while a connector turn exists to carry them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class BrainTurnRequest:
	run_id: str
	conversation_id: str
	prompt: str
	instructions: str
	knowledge: str
	session_id: str
	resume: bool
	model: str | None
	timeout_seconds: int

	def __post_init__(self) -> None:
		for name in ("run_id", "conversation_id", "prompt", "session_id"):
			if not str(getattr(self, name) or "").strip():
				raise ValueError(f"{name} is required")
		if self.timeout_seconds <= 0:
			raise ValueError("timeout_seconds must be positive")

	def to_dict(self) -> dict:
		return asdict(self)
