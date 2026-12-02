# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Single-emoji detection for reaction payloads, split out of ``whatsapp_messages``."""

from __future__ import annotations

_ZWJ, _VS15, _VS16, _KEYCAP = 0x200D, 0xFE0E, 0xFE0F, 0x20E3
_SINGLE_SYMBOLS = {0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x3030, 0x303D, 0x3297, 0x3299}


def _pictograph(cp: int) -> bool:
	return 0x1F000 <= cp <= 0x1FAFF or 0x2190 <= cp <= 0x2BFF or cp in _SINGLE_SYMBOLS


def is_single_emoji(text: str) -> bool:
	"""True when ``text`` is exactly one emoji grapheme (flags, keycaps, skin tones and ZWJ sequences included)."""
	cps = [ord(c) for c in text]
	if not cps or len(cps) > 32:
		return False
	first = cps[0]
	if chr(first) in "#*0123456789":
		return cps[1:] in ([_VS16, _KEYCAP], [_KEYCAP])
	if 0x1F1E6 <= first <= 0x1F1FF:
		return len(cps) == 2 and 0x1F1E6 <= cps[1] <= 0x1F1FF
	if not _pictograph(first):
		return False
	i = 1
	while i < len(cps):
		cp = cps[i]
		if cp in (_VS15, _VS16) or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F:
			i += 1
		elif cp == _ZWJ:
			if i + 1 >= len(cps) or not _pictograph(cps[i + 1]):
				return False
			i += 2
		else:
			return False
	return True
