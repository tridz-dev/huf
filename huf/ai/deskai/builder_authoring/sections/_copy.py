"""Small, safe Markdown subset to native text blocks: ## ###, lists, > quotes, **bold**, *italic*, [label](url)."""

from __future__ import annotations

import re
from collections.abc import Callable
from html import escape

from huf.ai.deskai.builder_authoring.schema import MAX_TEXT

from ._kit import Kit, S, rule
from ._slots import Field, clean_href, clean_text, safe_href

_LINK = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*([^*\s][^*]*)\*(?![*\w])")
_BULLET = re.compile(r"^[-*]\s+")
_NUMBER = re.compile(r"^\d+[.)]\s+")


def inline(value: str) -> str:
	"""One line of the subset to escaped inline HTML."""
	links: list[str] = []

	def keep(match: re.Match) -> str:
		label, target = _style(escape(match[1])), match[2]
		# validation already refused bad targets; this is what decides what reaches the page
		links.append(f'<a href="{escape(target)}">{label}</a>' if safe_href(target) else label)
		return f"\x00{len(links) - 1}\x00"

	# links leave the text while it is styled, so a star in an address cannot open a tag inside it
	styled = _style(escape(_LINK.sub(keep, value.replace("\x00", ""))))
	return re.sub(r"\x00(\d+)\x00", lambda m: links[int(m[1])], styled)


def _style(value: str) -> str:
	return _ITALIC.sub(r"<em>\1</em>", _BOLD.sub(r"<strong>\1</strong>", value))


def parse(source: str) -> list[tuple[str, str | list[str]]]:
	"""(kind, content) pairs; kind is h2, h3, p, ul, ol or quote."""
	out: list[tuple[str, str | list[str]]] = []
	for chunk in re.split(r"\n\s*\n", source.strip()):
		pending: list[str] = []
		for line in [part.strip() for part in chunk.splitlines() if part.strip()]:
			kind = _kind(line)
			if kind == "p":
				pending.append(line)
				continue
			if pending:
				out.append(("p", " ".join(pending)))
				pending = []
			body = re.sub(r"^(#{1,6}|>|[-*]|\d+[.)])\s*", "", line)
			if kind in ("ul", "ol", "quote") and out and out[-1][0] == kind:
				last = out[-1][1]
				out[-1] = (kind, [*last, body] if isinstance(last, list) else f"{last} {body}")
			else:
				out.append((kind, [body] if kind in ("ul", "ol") else body))
		if pending:
			out.append(("p", " ".join(pending)))
	return out


def _kind(line: str) -> str:
	if line.startswith("#"):
		return "h2" if re.match(r"^#{1,2}\s", line) else "h3"
	if line.startswith(">"):
		return "quote"
	if _BULLET.match(line):
		return "ul"
	return "ol" if _NUMBER.match(line) else "p"


def markdown(limit: int = MAX_TEXT, *, required: bool = False) -> Field:
	def check(value, path: str, error: Callable):
		text = clean_text(value, path, error, limit, multiline=True)
		for _, content in parse(text):
			for piece in content if isinstance(content, list) else [content]:
				for _, target in _LINK.findall(piece):
					clean_href(target, path, error)
		return text

	about = "text with blank lines between paragraphs; ## and ### headings, - lists, 1. lists, > quote, **bold**, *italic*, [label](url)"
	return Field(check, f"{about}; up to {limit} characters", required)


def blocks(k: Kit, path: str, source: str, *, measure: str = "68ch") -> list[dict]:
	"""Native, separately editable blocks for a text."""
	made = []
	d = k.design
	for i, (kind, content) in enumerate(parse(source)):
		where = f"{path}/{i}"
		width = S(maxWidth=measure)
		if kind == "h2":
			look = k.display((34, 32, 28)) | width | S(paddingTop="28px" if i else "0px")
			made.append(k.node(where, "h2", look, html=inline(content)))
		elif kind == "h3":
			made.append(
				k.node(
					where,
					"h3",
					k.type("item") | width | S(paddingTop="12px" if i else "0px"),
					html=inline(content),
				)
			)
		elif kind == "quote":
			look = k.display((30, 28, 24)) | width | rule("Left", k.tone["accent"], "3px")
			look = look | S(
				lineHeight="1.3",
				paddingLeft="28px",
				marginLeft="0px",
				marginRight="0px",
				marginTop="12px",
				marginBottom="12px",
				boxSizing="border-box",
			)
			made.append(k.node(where, "blockquote", look, html=inline(content)))
		elif kind in ("ul", "ol"):
			look = k.type("lead") | width | S(
				paddingLeft="1.3em", marginTop="0px", marginBottom="0px", fontSize="19px", lineHeight="1.6",
				listStyleType="disc" if kind == "ul" else "decimal", _tablet={"fontSize": "18px"}, _mobile={"fontSize": "17px"},
			)  # fmt: skip
			items = [
				k.node(f"{where}/{j}", "li", S(paddingLeft="0.3em", paddingBottom="6px"), html=inline(item))
				for j, item in enumerate(content)
			]
			made.append(k.node(where, kind, look, items))
		else:
			look = (
				k.type("lead")
				| width
				| S(
					fontSize="19px",
					lineHeight="1.68",
					textWrap="pretty",
					_tablet={"fontSize": "18px"},
					_mobile={"fontSize": "17px"},
				)
			)
			made.append(k.node(where, "p", look | S(fontFamily=d.font("body")), html=inline(content)))
	return made
