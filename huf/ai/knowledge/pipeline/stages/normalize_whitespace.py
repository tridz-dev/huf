"""``normalize_whitespace``: tidy spacing without touching words (idempotent)."""

from __future__ import annotations

import re

from ..base import Stage
from ._segments import rewrite_doc_text

_ODD_SPACES = re.compile("[\u00a0\u2000-\u200a\u202f\u205f\u3000\t\f\v]+")
_SPACES = re.compile(r"[ ]{2,}")
_TRAIL = re.compile(r"[ ]+\n")
_BLANKS = re.compile(r"\n{3,}")
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\ufeff]")


def normalize(text: str, collapse_blank_lines: bool = True, keep_tabs: bool = False) -> str:
	text = text.replace("\r\n", "\n").replace("\r", "\n")
	text = _ZERO_WIDTH.sub("", text)
	if keep_tabs:
		text = re.sub("[\u00a0\u2000-\u200a\u202f\u205f\u3000\f\v]+", " ", text)
	else:
		text = _ODD_SPACES.sub(" ", text)
	text = _SPACES.sub(" ", text)
	text = re.sub(r"[ \t]+\n", "\n", text) if keep_tabs else _TRAIL.sub("\n", text)
	if collapse_blank_lines:
		text = _BLANKS.sub("\n\n", text)
	return text


class NormalizeWhitespaceStage(Stage):
	name = "normalize_whitespace"
	phase = "preprocess"
	version = "1"
	config_schema = {
		"collapse_blank_lines": {"type": "boolean", "default": True},
		"keep_tabs": {"type": "boolean", "default": False},
	}

	def apply(self, doc, ctx, config):
		if not doc.text:
			return
		before = len(doc.text)
		rewrite_doc_text(
			doc, lambda seg, _p: normalize(seg, config["collapse_blank_lines"], config["keep_tabs"])
		)
		doc.trace.append({"stage": self.name, "chars_removed": before - len(doc.text)})
