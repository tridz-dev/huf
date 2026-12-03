"""Cross-source de-duplication of retrieved chunks.

The same document can be attached to several sources, so one passage can come back from each
and fill several of the top-N slots. Rows are collapsed by (document title, normalised text),
keeping the best-ranked occurrence and listing the other sources on it as ``also_in``.
"""

import hashlib
import re

_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)


def text_fingerprint(text) -> str:
	norm = _NON_WORD.sub(" ", str(text or "").lower()).strip()
	return hashlib.sha1(norm.encode("utf-8")).hexdigest()  # noqa: S324


def dedup_across_sources(rows: list[dict]) -> list[dict]:
	"""``rows`` must already be in final rank order; the first occurrence of a passage wins."""
	kept: dict[tuple, dict] = {}
	out: list[dict] = []
	for row in rows:
		if not str(row.get("text") or "").strip():
			out.append(row)  # nothing to compare: never collapse
			continue
		key = (str(row.get("title") or "").strip().lower(), text_fingerprint(row.get("text")))
		first = kept.get(key)
		if first is None or first["source"] == row["source"]:
			if first is None:
				kept[key] = row
			out.append(row)
			continue
		also = first.setdefault("also_in", [])
		if row["source"] not in also:
			also.append(row["source"])
	return out
