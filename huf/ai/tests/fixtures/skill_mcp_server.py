# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""A tiny MCP server over streamable HTTP that serves skills as resources. Tests only.

It speaks the JSON-RPC wire format directly with the standard library, so it behaves the same
for any installed ``mcp`` SDK version (mcp<2 and mcp>=2) and needs no SDK server API. App code
never imports this module; the discovery tests start it as a subprocess::

    SKILL_MCP_SHAPE=legacy python skill_mcp_server.py <port>

``SKILL_MCP_SHAPE`` picks what the server offers:

``legacy``      What the Figma server serves today: ``skill://index.json`` without digests or a
                file list, and the reference files only in ``resources/list``.
``sep``         SEP-2640: the ``io.modelcontextprotocol/skills`` extension is declared, with
                ``skills/list`` (one entry per page) and ``skills/get``, carrying digests.
``sep_broken``  The extension is declared but ``skills/list`` answers "method not found"; the
                legacy index and ``resources/list`` are still there (fall-through case).
``bare``        Resources only: no extension and no index.

Optional extras, for the fidelity and bounds tests (all off by default):

``SKILL_MCP_HOSTILE=1``      adds ``skill://acme/hostile-text/``: markup-like text (``Array<T>``,
                             JSX, ``->``, ``&&``), a ~255 KB file full of ``>`` and ``&``, and two
                             files whose paths cannot be stored (``<`` in the path, over 140 chars).
``SKILL_MCP_BULK=<n>``       adds ``skill://acme/bulk-skill/`` with ``n`` small reference files.
``SKILL_MCP_READ_DELAY=<s>`` sleeps ``s`` seconds before answering every ``resources/read``.
"""

import hashlib
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SKILLS_EXTENSION = "io.modelcontextprotocol/skills"
RESOURCES_PAGE_SIZE = 3
SKILLS_PAGE_SIZE = 1

_USE_FIGMA = (
	"---\nname: figma-use\ndescription: Drive the Figma plugin API.\n"
	"disable-model-invocation: false\n---\n# Use Figma\nRead references/gotchas.md first.\n"
)
_GENERATE = (
	"---\nname: figma-generate-design\ndescription: Translate a page into Figma.\n---\n" "# Generate design\n"
)
_GOTCHAS = "# Gotchas\nA reference file.\n"
_LAYOUT = "# Layout\nAnother reference file.\n"
_DOC = "# Docs\nNot part of any skill.\n"

# uri -> (text, mime type)
FILES = {
	"skill://figma/figma-use/SKILL.md": (_USE_FIGMA, "text/markdown"),
	"skill://figma/figma-use/references/gotchas.md": (_GOTCHAS, "text/markdown"),
	"skill://figma/figma-use/references/layout.md": (_LAYOUT, "text/markdown"),
	"skill://figma/figma-generate-design/SKILL.md": (_GENERATE, "text/markdown"),
	"file://figma/docs/overview.md": (_DOC, "text/markdown"),
}

_INDEX = {
	"$schema": "https://schemas.agentskills.io/discovery/0.2.0/schema.json",
	"skills": [
		{
			"name": "figma-use",
			"type": "skill-md",
			"description": "Drive the Figma plugin API.",
			"url": "skill://figma/figma-use/SKILL.md",
		},
		{
			"name": "figma-generate-design",
			"type": "skill-md",
			"description": "Translate a page into Figma.",
			"url": "skill://figma/figma-generate-design/SKILL.md",
		},
		{"name": "bundle", "type": "archive", "description": "ignored", "url": "skill://x.zip"},
	],
}

_FRONTMATTER = {
	"skill://figma/figma-use/SKILL.md": {
		"name": "figma-use",
		"description": "Drive the Figma plugin API.",
		"disable-model-invocation": False,
	},
	"skill://figma/figma-generate-design/SKILL.md": {
		"name": "figma-generate-design",
		"description": "Translate a page into Figma.",
	},
}

_SKILL_FILES = {
	"skill://figma/figma-use/SKILL.md": [
		"skill://figma/figma-use/SKILL.md",
		"skill://figma/figma-use/references/gotchas.md",
		"skill://figma/figma-use/references/layout.md",
	],
	"skill://figma/figma-generate-design/SKILL.md": ["skill://figma/figma-generate-design/SKILL.md"],
}


def _add_skill(path: str, description: str, skill_md_body: str, extra: dict[str, str]) -> None:
	"""Register ``skill://<path>/`` with SKILL.md and ``extra`` (relative path -> text) everywhere."""
	name = path.rsplit("/", 1)[-1]
	base = f"skill://{path}/"
	skill_uri = base + "SKILL.md"
	head = f"---\nname: {name}\ndescription: {description}\n---\n"
	FILES[skill_uri] = (head + skill_md_body, "text/markdown")
	for rel, text in extra.items():
		FILES[base + rel] = (text, "text/markdown")
	_FRONTMATTER[skill_uri] = {"name": name, "description": description}
	_SKILL_FILES[skill_uri] = [skill_uri, *[base + rel for rel in extra]]
	_INDEX["skills"].insert(
		0, {"name": name, "type": "skill-md", "description": description, "url": skill_uri}
	)


def _add_extra_skills() -> None:
	if os.environ.get("SKILL_MCP_HOSTILE") == "1":
		_add_skill(
			"acme/hostile-text",
			"Text that looks like markup.",
			"# Types\nPass `Array<SceneNode>` to figma.group().\n\n```tsx\n"
			'<Frame layout="auto">x</Frame>\n```\n\na -> b && c > d, x & y\n',
			{
				"references/jsx.md": '<Frame layout="auto">x</Frame>\nconst a: Map<string, Array<number>> = 1;\n',
				"references/heavy.md": ("<i>a</i> > b && c & d >= e\n" * 12000)[: 255 * 1000],
				"references/<x>.md": "path with angle brackets\n",
				"references/" + "d" * 140 + ".md": "path over 140 characters\n",
			},
		)
	count = int(os.environ.get("SKILL_MCP_BULK") or 0)
	if count:
		_add_skill(
			"acme/bulk-skill",
			"Many small files.",
			"# Bulk\nSee the references.\n",
			{f"references/f{i:03d}.md": f"# File {i}\n" + "body " * 40 + "\n" for i in range(count)},
		)


def _digest(text: str) -> str:
	return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _entry(uri: str) -> dict:
	return {
		"uri": uri,
		"frontmatter": _FRONTMATTER[uri],
		"resources": [
			{"uri": u, "digest": _digest(FILES[u][0]), "size": len(FILES[u][0].encode())}
			for u in _SKILL_FILES[uri]
		],
	}


def _resource_list() -> list[dict]:
	rows = []
	if SHAPE in ("legacy", "sep_broken"):
		rows.append({"uri": "skill://index.json", "name": "skill-index"})
	for uri, (text, mime) in FILES.items():
		rows.append(
			{
				"uri": uri,
				"name": uri.rsplit("/", 1)[-1],
				"mimeType": mime,
				"size": len(text.encode()),
				"description": (_FRONTMATTER.get(uri) or {}).get("description"),
			}
		)
	return rows


def _page(items: list, cursor, size: int):
	start = int(cursor) if cursor else 0
	chunk = items[start : start + size]
	nxt = str(start + size) if start + size < len(items) else None
	return chunk, nxt


SHAPE = os.environ.get("SKILL_MCP_SHAPE", "legacy")
READ_DELAY = float(os.environ.get("SKILL_MCP_READ_DELAY") or 0)
_add_extra_skills()
# Method calls seen, so tests can assert what a client did (GET /_calls).
CALLS: list[str] = []


def _capabilities() -> dict:
	caps = {"resources": {}}
	if SHAPE in ("sep", "sep_broken"):
		caps["extensions"] = {SKILLS_EXTENSION: {}}
	return caps


def _handle(method: str, params: dict):
	"""Return (result, None) or (None, error)."""
	if method == "initialize":
		return {
			"protocolVersion": params.get("protocolVersion"),
			"capabilities": _capabilities(),
			"serverInfo": {"name": "skill-fixture", "version": "0"},
		}, None
	if method == "ping":
		return {}, None
	if method == "resources/list":
		chunk, nxt = _page(_resource_list(), params.get("cursor"), RESOURCES_PAGE_SIZE)
		result = {"resources": chunk}
		if nxt:
			result["nextCursor"] = nxt
		return result, None
	if method == "resources/read":
		if READ_DELAY:
			time.sleep(READ_DELAY)
		uri = params.get("uri")
		if uri == "skill://index.json" and SHAPE in ("legacy", "sep_broken"):
			return {
				"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(_INDEX)}]
			}, None
		if uri in FILES:
			text, mime = FILES[uri]
			return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}, None
		return None, {"code": -32002, "message": f"Resource not found: {uri}"}
	if method == "skills/list" and SHAPE == "sep":
		entries = [_entry(u) for u in _SKILL_FILES]
		chunk, nxt = _page(entries, params.get("cursor"), SKILLS_PAGE_SIZE)
		result = {"resultType": "complete", "skills": chunk}
		if nxt:
			result["nextCursor"] = nxt
		return result, None
	if method == "skills/get" and SHAPE == "sep":
		uri = params.get("uri")
		if uri not in _SKILL_FILES:
			return None, {"code": -32602, "message": f"Not a skill: {uri}"}
		return {"resultType": "complete", "skill": _entry(uri)}, None
	return None, {"code": -32601, "message": f"Method not found: {method}"}


class _Handler(BaseHTTPRequestHandler):
	def log_message(self, *args):  # keep test output quiet
		pass

	def _send(self, status: int, payload=None):
		body = b"" if payload is None else json.dumps(payload).encode()
		self.send_response(status)
		if body:
			self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def do_GET(self):
		if self.path == "/_calls":
			return self._send(200, CALLS)
		self._send(405)  # no server-initiated SSE stream

	def do_DELETE(self):
		self._send(200)

	def do_POST(self):
		message = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
		if "id" not in message:  # a notification
			return self._send(202)
		CALLS.append(message["method"])
		result, error = _handle(message["method"], message.get("params") or {})
		reply = {"jsonrpc": "2.0", "id": message["id"]}
		reply.update({"error": error} if error else {"result": result})
		self._send(200, reply)


def main(port: int) -> None:
	ThreadingHTTPServer(("127.0.0.1", port), _Handler).serve_forever()


if __name__ == "__main__":
	main(int(sys.argv[1]))
