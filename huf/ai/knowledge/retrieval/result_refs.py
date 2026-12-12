"""Citation refs and image attachments for retrieved chunks."""


def _chunk_ref(result) -> str | None:
	"""Citation reference: explicit ref, else a url/ref-like metadata key."""
	ref = getattr(result, "ref", None)
	if ref:
		return ref
	meta = getattr(result, "metadata", None) or {}
	for key in ("ref", "source_url", "url", "reference"):
		if meta.get(key):
			return str(meta[key])
	return None


def images_for_result(metadata, can_read=None) -> list[dict]:
	"""``[{input, file, page, caption, url}]`` for an image chunk, else ``[]``.

	``can_read(input_name)`` is the access check; refs it denies are dropped.
	"""
	meta = metadata or {}
	ref = meta.get("image_ref")
	if meta.get("modality") != "image" or not isinstance(ref, dict) or not ref.get("input"):
		return []
	if can_read is not None and not can_read(ref["input"]):
		return []
	from ..api.images import image_url

	return [
		{
			"input": ref["input"],
			"file": ref.get("file"),
			"page": ref.get("page"),
			"caption": meta.get("image_caption") or "",
			"url": image_url(ref["input"], ref.get("page")),
		}
	]
