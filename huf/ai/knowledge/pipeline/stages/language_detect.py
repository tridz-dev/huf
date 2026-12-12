"""``language_detect``: write ``metadata.language`` (ISO 639-1 code).

Uses ``langdetect`` when installed (seeded, deterministic), otherwise a small
stopword heuristic over common languages. Writes ``und`` when unsure.
"""

from __future__ import annotations

import re

from ..base import Stage

_STOP = {
	"en": "the and of to in is that for it with as was on are this be by".split(),
	"es": "el la de que y en los se del las por un para con una es".split(),
	"fr": "le la les de des et en un une que du est pour dans qui au".split(),
	"de": "der die und das den ist von zu mit nicht ein eine auf für sich".split(),
	"pt": "o a os as de que e do da em um uma para com não é se".split(),
	"it": "il lo la gli di che e un una per con non è sono del della in".split(),
	"nl": "de het een van en in is dat op te voor met niet zijn aan".split(),
}


def heuristic_language(text: str, min_words: int = 5) -> str:
	words = re.findall(r"[^\W\d_]+", (text or "").lower())
	if len(words) < min_words:
		return "und"
	scores = {}
	for lang, stop in _STOP.items():
		s = set(stop)
		scores[lang] = sum(1 for w in words if w in s)
	best = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
	if best[0][1] == 0 or (len(best) > 1 and best[0][1] == best[1][1]):
		return "und"
	return best[0][0]


def detect(text: str, sample_chars: int) -> str:
	sample = (text or "")[:sample_chars]
	try:
		from langdetect import DetectorFactory
		from langdetect import detect as ld_detect

		DetectorFactory.seed = 0
		return ld_detect(sample)
	except ImportError:
		return heuristic_language(sample)
	except Exception:
		return "und"


class LanguageDetectStage(Stage):
	name = "language_detect"
	phase = "preprocess"
	version = "1"
	config_schema = {
		"sample_chars": {"type": "integer", "default": 5000},
		"overwrite": {"type": "boolean", "default": False},
	}

	def apply(self, doc, ctx, config):
		if not doc.text or (doc.metadata.get("language") and not config["overwrite"]):
			return
		doc.metadata = {**(doc.metadata or {}), "language": detect(doc.text, config["sample_chars"])}
