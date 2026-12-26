"""Small complete specs to learn the page format from. Fictional businesses; the copy is not for reuse.

Each ``<name>.json`` holds ``when`` (one line: which job it suits) and ``spec`` (a full page spec). The file named after
an archetype is the first example for it; ``landing-*`` are alternatives with another structure and look.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent


@cache
def names() -> tuple[str, ...]:
	return tuple(sorted(path.stem for path in HERE.glob("*.json")))


def get(archetype: str) -> dict[str, Any] | None:
	"""``{name, when, spec}`` for an archetype or an example name, or None. A fresh copy on every call."""
	if archetype not in names():
		return None
	return {"name": archetype, **json.loads((HERE / f"{archetype}.json").read_text(encoding="utf-8"))}


def index() -> dict[str, str]:
	"""Name to ``when``, to choose from without loading every spec into a prompt."""
	return {name: get(name)["when"] for name in names()}
