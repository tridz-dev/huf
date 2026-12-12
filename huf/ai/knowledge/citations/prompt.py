"""Wording the knowledge_search tool gives the model about citing and missing evidence."""

CITE_INSTRUCTION = (
	"Cite with exactly these bracketed numbers, for example [1]; never renumber them and do not write "
	"a Sources or References list (the app shows the sources)."
)
NO_COVERAGE = "The documents do not cover this. Do not state a policy you did not find."


def passage_label(n, title):
	return f"[{n}] {title or 'Untitled'}"
