"""``pii_mask``: best-effort regex PII masking before chunking and embedding.

Covered: email, IBAN (mod-97 checked), payment cards (Luhn checked), US SSN,
India Aadhaar/PAN, phone numbers. This is best-effort, NOT a compliance
guarantee: unusual formats and free-text names are not detected. Originals are
never stored and the stage trace holds counts only. Modes: ``mask`` (``[EMAIL]``),
``hash`` (``[EMAIL:1a2b3c4d]``, truncated SHA-256: short and low-entropy values
can be brute-forced, prefer ``mask`` for those) and ``drop`` (removed).
"""

from __future__ import annotations

import hashlib
import re

from ..base import Stage
from ._segments import rewrite_doc_text

MODES = ("mask", "hash", "drop")
ALL_TYPES = ("email", "iban", "card", "ssn", "aadhaar", "pan", "phone")

_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
_SSN = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])")
_AADHAAR = re.compile(r"(?<![\w-])[2-9]\d{3} \d{4} \d{4}(?![\w-])")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE = re.compile(r"(?<![\w-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d{2,4}(?:[ .-]\d{2,5}){1,4}(?![\w-])")


def luhn_ok(digits: str) -> bool:
	if not digits.isdigit() or not 13 <= len(digits) <= 19:
		return False
	total = 0
	for i, ch in enumerate(reversed(digits)):
		n = int(ch)
		if i % 2:
			n = n * 2 - 9 if n > 4 else n * 2
		total += n
	return total % 10 == 0


def iban_ok(value: str) -> bool:
	s = value.replace(" ", "")
	if not 15 <= len(s) <= 34:
		return False
	rearranged = s[4:] + s[:4]
	try:
		num = "".join(str(int(c, 36)) for c in rearranged)
		return int(num) % 97 == 1
	except ValueError:
		return False


def _digits(s: str) -> str:
	return re.sub(r"\D", "", s)


def _phone_ok(value: str) -> bool:
	n = len(_digits(value))
	return 9 <= n <= 15


# (type, pattern, validator) in priority order: earlier, more specific types win.
_RULES = [
	("email", _EMAIL, None),
	("iban", _IBAN, iban_ok),
	("card", _CARD, lambda v: luhn_ok(_digits(v))),
	("ssn", _SSN, None),
	("aadhaar", _AADHAAR, None),
	("pan", _PAN, None),
	("phone", _PHONE, _phone_ok),
]


def _replacement(kind: str, value: str, mode: str) -> str:
	if mode == "drop":
		return ""
	if mode == "hash":
		return f"[{kind.upper()}:{hashlib.sha256(value.encode()).hexdigest()[:8]}]"
	return f"[{kind.upper()}]"


def mask_text(text: str, types=ALL_TYPES, mode: str = "mask") -> tuple[str, dict]:
	"""Return ``(new_text, {type: count})``. Deterministic and idempotent."""
	counts: dict[str, int] = {}
	for kind, pattern, validator in _RULES:
		if kind not in types:
			continue

		def sub(m, kind=kind, validator=validator):
			value = m.group(0)
			if validator and not validator(value):
				return value
			counts[kind] = counts.get(kind, 0) + 1
			return _replacement(kind, value, mode)

		text = pattern.sub(sub, text)
	return text, counts


class PiiMaskStage(Stage):
	name = "pii_mask"
	phase = "preprocess"
	version = "1"
	config_schema = {
		"mode": {"type": "string", "default": "mask", "enum": list(MODES)},
		"types": {"type": "array", "default": list(ALL_TYPES)},
	}

	def apply(self, doc, ctx, config):
		types = config["types"]
		bad = sorted(set(types) - set(ALL_TYPES))
		if bad:
			raise ValueError(f"unknown PII types: {', '.join(bad)}")
		totals: dict[str, int] = {}

		def fn(seg, _page):
			new, counts = mask_text(seg, types, config["mode"])
			for k, n in counts.items():
				totals[k] = totals.get(k, 0) + n
			return new

		if doc.text:
			rewrite_doc_text(doc, fn)
		if doc.title:
			doc.title, _ = mask_text(doc.title, types, config["mode"])
		doc.trace.append({"stage": self.name, "masked": dict(sorted(totals.items()))})
