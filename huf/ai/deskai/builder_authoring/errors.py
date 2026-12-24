"""Errors of the Builder authoring engine. Every error says where, what and how to fix it."""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from typing import Any

from huf.ai.deskai.contracts import MAX_SHOWN, ContractError, SchemaError

MAX_ERRORS = 60


class BuilderError(ContractError):
	"""One refusal with a stable code, for example ``stale_revision``."""

	def __init__(self, code: str, message: str, fix: str | None = None):
		super().__init__(f"{message} {fix}" if fix else message)
		self.code = code
		self.fix = fix


class SpecError(SchemaError):
	"""Every problem of a spec or patch, in one round. ``errors`` holds {path, code, message, fix?, allowed?}.

	It extends SchemaError so that ``contracts.user_message`` keeps paths and allowed values intact.
	"""

	code = "invalid_spec"

	def __init__(self, errors: list[dict[str, Any]]):
		self.errors = list(errors)
		lines = [line(error) for error in self.errors[:MAX_SHOWN]]
		more = len(self.errors) - len(lines)
		if more > 0:
			lines.append(f"...and {more} more")
		ContractError.__init__(self, "\n".join(lines))


def line(error: dict[str, Any]) -> str:
	text = f"{error['path']}: {error['message']}"
	if error.get("fix"):
		text += f" {error['fix']}"
	if error.get("allowed"):
		text += f" Allowed: {', '.join(map(str, error['allowed']))}."
	return text


def near(value: Any, allowed: Iterable[str]) -> str | None:
	"""The closest allowed value, or None."""
	names = {str(name).lower(): str(name) for name in allowed}
	found = difflib.get_close_matches(str(value).lower(), list(names), n=1, cutoff=0.6)
	return names[found[0]] if found else None


class Collector:
	"""Gathers errors so that the caller sees all of them at once."""

	def __init__(self) -> None:
		self.errors: list[dict[str, Any]] = []
		self.attempts = 0  # every refusal, also one that is merged or over the cap; compare this, never len(errors)
		self.unsafe: set[str] = set()  # paths already refused as unsafe text; one error each is enough
		self.aliases: dict[str, str] = {}  # path inside the engine -> path the author wrote

	def error(
		self,
		path: str,
		code: str,
		message: str,
		fix: str | None = None,
		allowed: Iterable[Any] | None = None,
	) -> None:
		self.attempts += 1
		for inner, written in self.aliases.items():
			if path == inner or path.startswith((f"{inner}.", f"{inner}[")):
				path = written + path[len(inner) :]
				break
		if path in self.unsafe:
			return
		item: dict[str, Any] = {"path": path, "code": code, "message": message}
		if fix:
			item["fix"] = fix
		if allowed is not None:
			item["allowed"] = list(allowed)[:40]
		if item not in self.errors and len(self.errors) < MAX_ERRORS:
			self.errors.append(item)

	def refuse_text(self, path: str, code: str, message: str) -> None:
		self.error(path, code, message)
		self.unsafe.add(path)

	def choice(self, path: str, value: Any, allowed: Iterable[str], what: str, code: str = "unknown_value") -> bool:
		"""True when value is one of allowed; otherwise records an error with the nearest match."""
		names = [str(name) for name in allowed]
		if isinstance(value, str) and value in names:
			return True
		guess = near(value, names)
		self.error(path, code, f"{value!r} is not a known {what}.", f"Use {guess!r}." if guess else None, names)
		return False

	def raise_if_any(self) -> None:
		if self.errors:
			raise SpecError(self.errors)
