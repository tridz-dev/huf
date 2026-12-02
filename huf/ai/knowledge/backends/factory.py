"""One way to open a backend for a Knowledge Source: always with its full stored config.

Initializing with an empty config makes external backends fall back to defaults
(Chroma local files, Weaviate on localhost), so deletes silently miss the real server.
"""


def open_backend(source):
	"""Return an initialized backend for ``source`` (a Knowledge Source doc)."""
	from huf.ai.knowledge.backends import get_backend
	from huf.ai.knowledge.indexer import _build_backend_config

	backend = get_backend(source.knowledge_type)()
	backend.initialize(source.name, _build_backend_config(source))
	return backend
