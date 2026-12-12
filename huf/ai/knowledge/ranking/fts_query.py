"""Build a safe FTS5 MATCH expression from a free-text question."""

import re

MAX_FTS_TERMS = 32

_STOPWORDS = frozenset(
	"a an the i me my we our you your it its is are was were be been am do does did to of for in on at by "
	"and or but if so as with from about into than then that this these those there what when where which "
	"who whom how why can could will would should shall may might have has had not no any some them they "
	"he she his her us".split()
)


def build_fts_query(query: str):
	"""Return an OR-joined expression of quoted word tokens, or None when there is nothing to match.

	Only word characters survive, so quotes, parentheses and operators (AND OR NOT NEAR * ^ : -)
	can never reach FTS5 syntax. Stopwords are dropped unless that would leave nothing.
	"""
	tokens = re.findall(r"\w+", query or "")
	seen, terms = set(), []
	for tok in tokens:
		key = tok.lower()
		if key not in seen:
			seen.add(key)
			terms.append(tok)
	content = [t for t in terms if t.lower() not in _STOPWORDS]
	terms = (content or terms)[:MAX_FTS_TERMS]
	if not terms:
		return None
	return " OR ".join(f'"{t}"' for t in terms)
