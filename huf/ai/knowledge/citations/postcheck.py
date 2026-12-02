"""Post-check of a final answer against the run's persisted citations.

Models sometimes renumber the passages ("[2]" for the second source they used), write their
own "Sources:" list, or name files instead of using markers. ``normalize_answer`` repairs
what it can safely and reports which persisted citations the answer really used. It never
mutates its input; the raw answer stays stored, only the displayed text is derived.
The TypeScript mirror is frontend/src/lib/knowledge/normalizeAnswer.ts (keep them in step).
"""

import json
import re

_MARKER = re.compile(r"\[(\d{1,3})\](?!\()")
_HEADING = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?[*_]*[ \t]*(?:sources?|references?)[ \t]*[*_]*[ \t]*:?[ \t]*[*_]*[ \t]*$", re.I | re.M)
_BULLET = re.compile(r"^[ \t]*[-*•][ \t]+\S")
_NUMBERED = re.compile(r"^[ \t]*(?:[-*•][ \t]+)?(?:\[(\d{1,3})\]|(\d{1,3})[.)])")


def _first_n_by_title(citations):
	out = {}
	for c in citations:
		title = (c.get("title") or "").strip()
		if title and title.lower() not in out:
			out[title.lower()] = int(c["n"])
	return out


def _is_item(line, by_title):
	low = line.lower()
	return bool(_NUMBERED.match(line) or _BULLET.match(line) or any(t in low for t in by_title))


def _split_sources_tail(text, by_title):
	"""Return (body, tail_lines) when the answer ends in a Sources/References list, else (text, None)."""
	matches = list(_HEADING.finditer(text))
	if not matches:
		return text, None
	m = matches[-1]
	lines = [ln for ln in text[m.end():].splitlines() if ln.strip()]
	if not lines or not all(_is_item(ln, by_title) for ln in lines):
		return text, None
	return text[: m.start()].rstrip().rstrip("-").rstrip(), lines


def _list_map(lines, by_title):
	"""Map the model's own list numbers to real citation numbers via the file names it listed."""
	mapping = {}
	for ln in lines:
		num = _NUMBERED.match(ln)
		if not num:
			continue
		model_n = int(num.group(1) or num.group(2))
		low = ln.lower()
		for title, n in by_title.items():
			if title in low:
				mapping[model_n] = n
				break
	return mapping


def _title_refs(body, by_title):
	"""Rewrite filename-style references to [n]; return (text, used numbers)."""
	used = []
	for title, n in by_title.items():
		t = re.escape(title)
		grouped = re.compile(r"[\[(][^\[\]()\n]*" + t + r"[^\[\]()\n]*[\])]", re.I)
		bare = re.compile(r"(?:\bsources?:[ \t]*)?`?" + t + r"`?", re.I)
		new = grouped.sub(f"[{n}]", body)
		if new == body:
			new = bare.sub(f"[{n}]", body)
		if new != body:
			body = new
			used.append(n)
	return body, used


def normalize_answer(text, citations):
	"""Return {"text", "cited", "cited_via", "stripped", "mapped", "dropped_sources"} for ``text``."""
	text = text or ""
	known = {int(c["n"]) for c in citations}
	by_title = _first_n_by_title(citations)
	body, tail = _split_sources_tail(text, by_title)
	mapping = _list_map(tail, by_title) if tail else {}
	stripped, cited = [], []

	def fix(m):
		n = int(m.group(1))
		target = mapping.get(n, n if n in known else None)
		if target is None:
			stripped.append(n)
			return ""
		if target not in cited:
			cited.append(target)
		return f"[{target}]"

	fixed = _MARKER.sub(fix, body)
	via = "marker"
	if not cited and by_title:
		fixed, cited = _title_refs(fixed, by_title)
		via = "filename"
	fixed = re.sub(r"[ \t]+([.,;:!?])", r"\1", fixed) if stripped else fixed
	return {
		"text": fixed if (tail is not None or stripped or cited) else text,
		"cited": cited,
		"cited_via": via if cited else None,
		"stripped": stripped,
		"mapped": {k: v for k, v in mapping.items() if k != v},
		"dropped_sources": tail is not None,
	}


def mark_run_citations(run_name, answer):
	"""Write ``cited`` flags into Agent Run.knowledge_citations. Never raises."""
	import frappe

	try:
		raw = frappe.db.get_value("Agent Run", run_name, "knowledge_citations")
		citations = json.loads(raw) if raw else []
		if not citations:
			return None
		result = normalize_answer(answer, citations)
		cited = set(result["cited"])
		for c in citations:
			c["cited"] = int(c["n"]) in cited
			c["cited_via"] = result["cited_via"] if c["cited"] else None
		frappe.db.set_value(
			"Agent Run", run_name, "knowledge_citations", json.dumps(citations), update_modified=False
		)
		return result
	except Exception:  # noqa: BLE001
		frappe.log_error(title="Knowledge citation post-check failed", message=frappe.get_traceback())
		return None
