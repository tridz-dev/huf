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
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[ \t]*$|$(?![\s\S]))", re.M | re.S)
_INLINE = re.compile(r"(?<!`)(`+)(?!`)([^\n]+?)(?<!`)\1(?!`)")
_LINK = re.compile(r"\[[^\[\]\n]*\]\([^)\n]*\)")
_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_HOLE = re.compile("\ue000(\\d+)\ue001")
# A title only counts as a whole token: not glued to word characters, path or hyphen parts.
_L, _R = r"(?<![\w/@.-])", r"(?![\w/@-])(?!\.\w)"


def _mask(text, patterns, held, unwrap=()):
	"""Swap code (and other protected spans) for placeholders; ``unwrap`` titles lose their backticks."""
	def hold(m):
		inner = m.group(2) if m.re is _INLINE else None
		if inner is not None and inner.strip().lower() in unwrap:
			return inner.strip()
		held.append(m.group(0))
		return f"\ue000{len(held) - 1}\ue001"

	for p in patterns:
		text = p.sub(hold, text)
	return text


def _unmask(text, held):
	# Placeholders nest (an inline span can sit in a held fence only if masked later), so unwind in reverse.
	for _ in range(2):
		text = _HOLE.sub(lambda m: held[int(m.group(1))], text)
	return text


def _first_n_by_title(citations):
	out = {}
	for c in citations:
		title = (c.get("title") or "").strip()
		if title and title.lower() not in out:
			out[title.lower()] = int(c["n"])
	return out


def _strong(title):
	return bool(_EXT.search(title)) or len(title) >= 6


def _line_titles(line, by_title):
	"""Titles a Sources line names: a clear title, or a short one only when it is the whole entry."""
	low = line.lower().replace("`", "")
	entry = re.sub(r"^[\s\-*•]*(?:\[\d{1,3}\]|\d{1,3}[.)])?[\s\-*•]*", "", low).strip(" \t.*_\"'")
	out = []
	for title in by_title:
		hit = re.search(_L + re.escape(title) + _R, low) if _strong(title) else entry == title
		if hit:
			out.append(title)
	return out


def _is_item(line, by_title):
	return bool(_NUMBERED.match(line) or _BULLET.match(line) or _line_titles(line, by_title))


def _maps_to_citation(line, by_title, known):
	num = _NUMBERED.match(line)
	if num and int(num.group(1) or num.group(2)) in known:
		return True
	return bool(_line_titles(line, by_title))


def _split_sources_tail(text, by_title, known):
	"""Return (body, tail_lines) when the answer ends in a Sources/References list naming a citation, else (text, None)."""
	matches = list(_HEADING.finditer(text))
	if not matches:
		return text, None
	m = matches[-1]
	lines = [ln for ln in text[m.end():].splitlines() if ln.strip()]
	if not lines or not all(_is_item(ln, by_title) for ln in lines):
		return text, None
	if not any(_maps_to_citation(ln, by_title, known) for ln in lines):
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
		hits = _line_titles(ln, by_title)
		if hits:
			mapping[model_n] = by_title[hits[0]]
	return mapping


def _title_refs(body, by_title):
	"""Rewrite clear source mentions of a title to [n]; return (text, used numbers).

	Grouped ("[file.md]", "(Source: file.md)") and bare file names count; a short or plain-word title
	only counts after "Source:" or in quotes, so ordinary prose is never rewritten.
	"""
	held = []
	masked = _mask(body, [_FENCE, _LINK], held)
	masked = _mask(masked, [_INLINE], held, unwrap=set(by_title))
	used = []
	for title, n in by_title.items():
		t = _L + re.escape(title) + _R
		alts = [r"(?<![\w])sources?:[ \t]*`?" + t + "`?", "[\"\u201c\u2018']" + t + "[\"\u201d\u2019']"]
		if _EXT.search(title):
			alts.append("`?" + t + "`?")
		bare = re.compile("|".join(alts), re.I)
		new = masked
		if _strong(title):
			grouped = re.compile(r"[\[(][^\[\]()\n]*" + t + r"[^\[\]()\n]*[\])]", re.I)
			new = grouped.sub(f"[{n}]", masked)
		if new == masked:
			new = bare.sub(f"[{n}]", masked)
		if new != masked:
			masked = new
			used.append(n)
	return _unmask(masked, held), used


def normalize_answer(text, citations):
	"""Return {"text", "cited", "cited_via", "stripped", "mapped", "dropped_sources"} for ``text``."""
	text = text or ""
	known = {int(c["n"]) for c in citations}
	by_title = _first_n_by_title(citations)
	held = []
	masked = _mask(text, [_FENCE, _INLINE], held)
	body, tail = _split_sources_tail(masked, by_title, known)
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
	fixed = re.sub(r"[ \t]+([.,;:!?])", r"\1", fixed) if stripped else fixed
	fixed = _unmask(fixed, held)
	via = "marker"
	if not cited and by_title:
		fixed, cited = _title_refs(fixed, by_title)
		via = "filename"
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
