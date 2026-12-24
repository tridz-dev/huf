"""Ranked keyword search over an agent's tool catalog (field-weighted BM25, no dependencies)."""

import math
import re

_WEIGHTS = {"tool_name": 3.0, "service": 1.5, "description": 1.0}
_STOPWORDS = frozenset("a an and any for from in into is it me my of on or please some that the this to with you your".split())
_K1 = 1.2
_B = 0.5
_PARTIAL = 0.5  # "mail" inside "email" counts for half a match
_MIN_PARTIAL = 3


def _tokens(text: str) -> list[str]:
	spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text or "")
	return [_singular(word) for word in re.findall(r"[^\W_]+", spaced.lower())]


def _singular(word: str) -> str:
	if len(word) > 4 and word.endswith("ies"):
		return word[:-3] + "y"
	if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
		return word[:-1]
	return word


def rank_tools(entries: list[dict], query: str, limit: int) -> list[dict]:
	"""Best matches first. Any query word may match; an empty query returns the first entries."""
	words = list(dict.fromkeys(_tokens(query)))
	words = [word for word in words if word not in _STOPWORDS] or words
	if not words:
		return entries[:limit]

	docs = [{field: _tokens(entry.get(field)) for field in _WEIGHTS} for entry in entries]
	average = {field: (sum(len(doc[field]) for doc in docs) / len(docs) if docs else 0) or 1 for field in _WEIGHTS}

	scores = [0.0] * len(docs)
	for word in words:
		frequency = [_frequency(word, doc, average) for doc in docs]
		matching = sum(1 for value in frequency if value)
		rarity = math.log(1 + (len(docs) - matching + 0.5) / (matching + 0.5))
		for index, value in enumerate(frequency):
			scores[index] += rarity * value * (_K1 + 1) / (value + _K1)

	order = sorted((index for index, score in enumerate(scores) if score > 0), key=lambda index: -scores[index])
	return [entries[index] for index in order[:limit]]


def _frequency(word: str, doc: dict, average: dict) -> float:
	total = 0.0
	for field, weight in _WEIGHTS.items():
		count = sum(
			1.0 if token == word else _PARTIAL if len(word) >= _MIN_PARTIAL and word in token else 0.0
			for token in doc[field]
		)
		total += weight * count / (1 - _B + _B * len(doc[field]) / average[field])
	return total
