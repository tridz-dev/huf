"""Optional embedding output size ("Embedding size") passed to LiteLLM as ``dimensions=``."""

# Model-name fragments whose APIs accept a reduced output size.
_SUPPORTED = ("text-embedding-3", "gemini-embedding")


def supports_dimensions(model: str | None) -> bool:
	m = (model or "").lower()
	return any(key in m for key in _SUPPORTED)


def check_embedding_dimensions(model: str | None, dimensions: int | None) -> str | None:
	"""Plain-language problem with the chosen size, or None when it is fine (empty = model default)."""
	if not dimensions:
		return None
	if dimensions < 0:
		return "Embedding size must be a positive number."
	if not supports_dimensions(model):
		return (
			f"{model or 'This embedding model'} does not support a custom embedding size. "
			"Leave Embedding size empty to use the model default."
		)
	return None


def apply_embedding_size(doc) -> None:
	"""Validate a Knowledge Source's Embedding size and make Vector Dimension follow it."""
	import frappe
	from frappe import _

	size = doc.get("embedding_dimensions") or None
	problem = check_embedding_dimensions(doc.get("embedding_model"), size)
	if problem:
		frappe.throw(_(problem))
	if size:
		doc.vector_dimension = int(size)
