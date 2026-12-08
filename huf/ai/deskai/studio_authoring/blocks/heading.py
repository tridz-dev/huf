"""Section heading block."""

from __future__ import annotations

from typing import Any

from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._util import _object
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "heading"


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = _object(raw, {"kind", "text"})
	return {"kind": KIND, "text": _plain(row["text"], 160)}


def compile(block: dict, ctx) -> list[dict]:
	return [_text(f"heading-{ctx.index}", block["text"], "h2", "text-xl")]
