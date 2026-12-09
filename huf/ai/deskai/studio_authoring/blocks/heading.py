"""Section heading block."""

from __future__ import annotations

from typing import Any

from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._util import _object, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "heading"
SPEC = obj({"kind": enum([KIND]), "text": string(160)}, ["kind", "text"], "A section heading.")



def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	return {"kind": KIND, "text": _label(row["text"], 160)}


def compile(block: dict, ctx) -> list[dict]:
	return [_text(f"heading-{ctx.index}", block["text"], "h2", "text-xl")]
