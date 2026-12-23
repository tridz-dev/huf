"""Scanners for compiled Builder trees and generated data scripts, with checks of the scanners.

They describe what a visitor's browser, Jinja or the script executor would act on, independently of
how the compiler tries to prevent it.
"""

# ruff: noqa: S101, S102

from __future__ import annotations

import ast
import html
import json
import re
from html.parser import HTMLParser
from types import SimpleNamespace

from huf.ai.deskai.tests.test_builder_adversarial_env import DB, D, Site

JINJA = ("{{", "{%", "{#", ".__")
FORBIDDEN_TAGS = {
	"script",
	"style",
	"iframe",
	"object",
	"embed",
	"link",
	"meta",
	"base",
	"form",
	"svg",
	"math",
	"template",
}
URL_KEYS = {
	"href",
	"src",
	"action",
	"formaction",
	"poster",
	"srcset",
	"xlink:href",
	"data",
	"darksrc",
	"background",
}
SAFE_URL = re.compile(r"^(?:/(?!/)|#|https?://|mailto:|tel:|[A-Za-z0-9_.-]+(?:[/?#]|$))", re.I)


def as_tree(value):
	return json.loads(value) if isinstance(value, str) else value


def walk(blocks):
	for block in blocks if isinstance(blocks, list) else [blocks]:
		yield block
		yield from walk(block.get("children") or [])


def url_problem(value):
	text = re.sub(
		r"[\x00-\x20\x7f-\xa0\u200b-\u200f\u2028\u2029\ufeff]", "", html.unescape(html.unescape(str(value)))
	)
	return (
		None
		if text == "" or (SAFE_URL.match(text) and not re.match(r"(?i)^(java|vb)script|^data:", text))
		else text
	)


class _Html(HTMLParser):
	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.bad = []

	def handle_starttag(self, tag, attrs):
		if tag in FORBIDDEN_TAGS:
			self.bad.append(f"<{tag}>")
		for key, value in attrs:
			if key.startswith("on") or (key == "style" and "url(" in str(value)):
				self.bad.append(f"{tag}@{key}")
			if key in URL_KEYS and url_problem(value or ""):
				self.bad.append(f"{tag}@{key}={value}")


def tree_problems(tree) -> list[str]:
	"""Everything in a compiled tree that would run code or a template when the page is rendered."""
	bad = []
	for block in walk(as_tree(tree)):
		where = block.get("blockId")
		if str(block.get("element") or "").lower() in FORBIDDEN_TAGS:
			bad.append(f"{where}: element {block['element']}")
		for key in ("innerHTML", "innerText"):
			if block.get(key):
				parser = _Html()
				parser.feed(str(block[key]))
				bad += [f"{where}: {p}" for p in parser.bad]
		for group in ("attributes", "customAttributes"):
			for key, value in (block.get(group) or {}).items():
				if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:.-]*", str(key)) or str(key).lower().startswith(
					"on"
				):
					bad.append(f"{where}: attribute {key!r}")
				if str(key).lower() in URL_KEYS and url_problem(value):
					bad.append(f"{where}: {key}={value!r}")
		for group in ("baseStyles", "rawStyles", "mobileStyles", "tabletStyles"):
			for key, value in (block.get(group) or {}).items():
				if re.search(r"[;{}<>]|expression\(|javascript:|@import", f"{key}:{value}", re.I):
					bad.append(f"{where}: style {key}={value!r}")
		if block.get("blockClientScript") or block.get("blockDataScript"):
			bad.append(f"{where}: script on a block")
	flat = json.dumps(as_tree(tree), ensure_ascii=False)
	return bad + [f"template marker {m!r}" for m in JINJA if m in flat]


SCRIPT_CALLS = {"get_all", "get_list", "get", "count", "exists", "append", "replace", "str", "len", "bool", "text",
	"update", "join", "strip", "rstrip", "strftime", "chr", "split", "startswith", "lower", "range", "enumerate", "url", "int", "isinstance"}  # fmt: skip


def script_problems(source: str) -> list[str]:
	"""Calls and imports in a generated data script outside the small vocabulary it needs."""
	tree = ast.parse(source)
	defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
	bad = []
	for node in ast.walk(tree):
		if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Lambda)):
			bad.append(type(node).__name__)
		if isinstance(node, ast.Call):
			name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "?")
			if name not in SCRIPT_CALLS | defined:
				bad.append(f"call {name}")
	return bad


def run_script(site: Site, source: str, **form) -> D:
	"""Run a data script as Guest with only what Builder's restricted executor offers."""
	data, db = D(), DB(site)
	api = SimpleNamespace(
		db=SimpleNamespace(get_all=db.get_all, get_list=db.get_all, count=db.count, exists=db.exists),
		form_dict=D(form),
		session=SimpleNamespace(user="Guest"),
	)
	safe = {
		"str": str,
		"chr": chr,
		"len": len,
		"bool": bool,
		"int": int,
		"range": range,
		"enumerate": enumerate,
		"isinstance": isinstance,
	}
	exec(compile(source, "page_data_script", "exec"), {"__builtins__": safe, "frappe": api, "data": data})
	return data


def test_problem_finder_sees_known_payloads():
	def one(**kw):
		return tree_problems([{"blockId": "x", "element": "a", **kw}])

	assert one(attributes={"href": "java\tscript:alert(1)"})
	assert one(attributes={"href": "&#106;avascript:alert(1)"})
	assert one(attributes={"href": " data:text/html,x"})
	assert one(attributes={"href": "//evil.example"})
	assert one(attributes={"onclick": "x"})
	assert one(innerHTML="<img src=x onerror=alert(1)>")
	assert one(innerHTML="{{ frappe.db }}")
	assert not one(attributes={"href": "/books/x"}, innerHTML="a &lt;script&gt; b")
