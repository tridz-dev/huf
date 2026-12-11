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
``frappe``      What Frappe v16.64+ serves at ``/api/v2/mcp`` (see ``frappe/mcp/skills.py``): the
                extension is declared with ``directoryRead``, ``resources/list`` is empty, and
                ``skills/list`` pages at 50 with a base64 cursor over every ``SKILL.md`` URI sorted
                (a skill that fails validation takes up a slot and is then dropped, so a page can be
                short). Entries carry no ``mimeType``. URIs are ``skill://<app>/<skill>/...`` with
                percent-encoded paths. A request without ``MCP-Protocol-Version`` is legacy
                (2025-11-25) and has ``ttlMs`` and ``cacheScope`` stripped; ``2026-07-28`` keeps them;
                any other value is HTTP 400 with JSON-RPC ``-32022``. Unknown URIs are ``-32602``.

Optional extras, for the fidelity and bounds tests (all off by default):

``SKILL_MCP_HOSTILE=1``      adds ``skill://acme/hostile-text/``: markup-like text (``Array<T>``,
                             JSX, ``->``, ``&&``), a ~255 KB file full of ``>`` and ``&``, and two
                             files whose paths cannot be stored (``<`` in the path, over 140 chars).
``SKILL_MCP_BULK=<n>``       adds ``skill://acme/bulk-skill/`` with ``n`` small reference files.
``SKILL_MCP_READ_DELAY=<s>`` sleeps ``s`` seconds before answering every ``resources/read``.

Extras for the ``frappe`` shape only:

``SKILL_MCP_FAIL=<401|403|404|406|version>``  every request but ``initialize`` is refused the way
                Frappe's gates refuse it (``version``: HTTP 400, ``-32022``; the others answer the
                request itself, ``initialize`` included).
``SKILL_MCP_BREAK_LIST=1``   ``skills/list`` answers "method not found" although the extension is declared.
``SKILL_MCP_LIE_SIZE=1``     one file is declared one byte larger than it is.
"""

import base64
import hashlib
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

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


# --------------------------------------------------------------------------- the ``frappe`` shape

LEGACY_VERSION = "2025-11-25"
LATEST_VERSION = "2026-07-28"
FRAPPE_PAGE_SIZE = 50
FRAPPE_FILES: dict[str, bytes] = {}  # "app/skill/path" -> content
FRAPPE_FRONT: dict[str, dict] = {}  # "app/skill/SKILL.md" -> frontmatter (the object the entry carries)
_FAIL = os.environ.get("SKILL_MCP_FAIL", "")


def _frappe_skill(path: str, name: str, description: str, body: str, extra: dict | None = None) -> None:
	"""Add ``path`` (``app/skill``) with a SKILL.md whose frontmatter is ``name`` and ``description``."""
	front = {"name": name, "description": description}
	text = f"---\nname: {name}\ndescription: {description}\n---\n{body}"
	FRAPPE_FILES[f"{path}/SKILL.md"] = text.encode()
	FRAPPE_FRONT[f"{path}/SKILL.md"] = front
	for rel, content in (extra or {}).items():
		FRAPPE_FILES[f"{path}/{rel}"] = content if isinstance(content, bytes) else content.encode()


def _build_frappe_catalog() -> None:
	_frappe_skill(
		"frappe/studio-app-building", "studio-app-building", "Build Studio apps.", "# Studio\n",
		{"DESIGN.md": "# Design\n", "RULES.md": "# Rules\n"},
	)  # fmt: skip
	for i in range(60):
		name = f"fx-skill-{i:03d}"
		_frappe_skill(
			f"fxapp/{name}", name, f"Generated skill {i}.", f"# {name}\n",
			{"references/ref.md": f"# Reference {i}\n"},
		)  # fmt: skip
	_frappe_skill(
		"fxapp/fx-notes", "fx-notes", "File names that need percent-encoding.", "# Notes\n",
		{"references/my notes.md": "# My notes\n", "references/caf\u00e9.md": "# Caf\u00e9\n"},
	)  # fmt: skip
	_frappe_skill(
		"fxapp/fx-parent", "fx-parent", "Holds a nested skill.", "# Parent\n", {"references/p.md": "# P\n"}
	)
	_frappe_skill("fxapp/fx-parent/skills/fx-nested", "fx-nested", "Nested in another skill.", "# Nested\n")
	_frappe_skill(
		"fxapp/fx-binary", "fx-binary", "A binary file next to text.", "# Binary\n",
		{"assets/logo.png": bytes(range(256)), "references/latin1.md": b"caf\xe9", "references/ok.md": "# Ok\n"},
	)  # fmt: skip
	# Frappe drops a skill whose frontmatter name is not its folder name, after counting it in the page.
	_frappe_skill("fxapp/fx-invalid", "not-the-folder", "Name does not match the folder.", "# Invalid\n")


def _frappe_uri(path: str) -> str:
	return "skill://" + quote(path, safe="/")


def _frappe_path(uri) -> str | None:
	"""The catalog path of a canonical ``skill://`` URI, else None."""
	if not isinstance(uri, str) or not uri.startswith("skill://"):
		return None
	path = unquote(uri[len("skill://") :])
	return path if _frappe_uri(path) == uri else None


def _frappe_cache(version: str) -> dict:
	return {"ttlMs": 300000, "cacheScope": "private"} if version == LATEST_VERSION else {}


def _frappe_entry(skill_md_path: str) -> dict | None:
	"""The ``skills/list`` entry, or None for a skill Frappe would drop."""
	front = FRAPPE_FRONT[skill_md_path]
	folder = skill_md_path.rsplit("/", 2)[-2]
	if front["name"] != folder:
		return None
	root = skill_md_path.rsplit("/", 1)[0] + "/"
	lie = os.environ.get("SKILL_MCP_LIE_SIZE") == "1" and skill_md_path == "fxapp/fx-notes/SKILL.md"
	resources = []
	for path in sorted(p for p in FRAPPE_FILES if p.startswith(root)):
		content = FRAPPE_FILES[path]
		size = len(content) + (1 if lie and path.endswith("my notes.md") else 0)
		resources.append(
			{
				"uri": _frappe_uri(path),
				"digest": "sha256:" + hashlib.sha256(content).hexdigest(),
				"size": size,
			}
		)
	return {"uri": _frappe_uri(skill_md_path), "frontmatter": front, "resources": resources}


def _cursor_start(items: list[str], cursor, scope: str) -> int | None:
	"""Index just after the item a cursor names, or None for a cursor that is not ours."""
	if cursor is None:
		return 0
	try:
		prefix, after = base64.b64decode(cursor, validate=True).decode().split("\n", 1)
		return items.index(after) + 1 if prefix == scope else None
	except Exception:  # noqa: BLE001
		return None


def _frappe_page(items: list[str], cursor, scope: str):
	start = _cursor_start(items, cursor, scope)
	if start is None:
		return None, None, {"code": -32602, "message": "Invalid pagination cursor"}
	chunk = items[start : start + FRAPPE_PAGE_SIZE]
	nxt = None
	if start + FRAPPE_PAGE_SIZE < len(items):
		nxt = base64.b64encode(f"{scope}\n{chunk[-1]}".encode()).decode()
	return chunk, nxt, None


def _frappe_handle(method: str, params: dict, version: str):
	cache = _frappe_cache(version)
	unknown = {"code": -32602, "message": "Unknown skill resource"}
	if method == "initialize":
		return {
			"protocolVersion": LEGACY_VERSION,  # Frappe answers initialize only for the legacy revision
			"capabilities": {
				"tools": {"listChanged": False},
				"resources": {},
				"extensions": {SKILLS_EXTENSION: {"directoryRead": True}},
			},
			"serverInfo": {"name": "frappe_fixture", "version": "16.64.0"},
		}, None
	if method == "ping":
		return {}, None
	if method == "resources/list":
		return {"resources": []}, None
	if method == "skills/list":
		if os.environ.get("SKILL_MCP_BREAK_LIST") == "1":
			return None, {"code": -32601, "message": "Method not found: skills/list"}
		uris = sorted(_frappe_uri(p) for p in FRAPPE_FILES if p.endswith("/SKILL.md"))
		chunk, nxt, error = _frappe_page(uris, params.get("cursor"), "skills")
		if error:
			return None, error
		skills = [e for e in (_frappe_entry(_frappe_path(u)) for u in chunk) if e is not None]
		result = {"skills": skills, **cache}
		if nxt:
			result["nextCursor"] = nxt
		return result, None
	path = _frappe_path(params.get("uri"))
	if method == "skills/get":
		if path is None or path not in FRAPPE_FRONT or _frappe_entry(path) is None:
			return None, unknown
		return {"skill": _frappe_entry(path), **cache}, None
	if method == "resources/read":
		if path is None or path not in FRAPPE_FILES:
			return None, unknown
		raw = FRAPPE_FILES[path]
		row = {"uri": params["uri"], "mimeType": "text/markdown" if path.endswith(".md") else "image/png"}
		try:
			row["text"] = raw.decode()
		except UnicodeDecodeError:
			row["blob"] = base64.b64encode(raw).decode()
		return {"contents": [row], **cache}, None
	if method == "resources/directory/read":
		prefix = (path or "") + "/"
		names = sorted({p[len(prefix) :].split("/", 1)[0] for p in FRAPPE_FILES if p.startswith(prefix)})
		if path is None or not names:
			return None, unknown
		return {"resources": [{"uri": _frappe_uri(prefix + n), "name": n} for n in names], **cache}, None
	return None, {"code": -32601, "message": f"Method not found: {method}"}


if os.environ.get("SKILL_MCP_SHAPE") == "frappe":
	_build_frappe_catalog()


def _handle(method: str, params: dict, version: str = LEGACY_VERSION):
	"""Return (result, None) or (None, error)."""
	if SHAPE == "frappe":
		return _frappe_handle(method, params, version)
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

	def _frappe_gate(self, message: dict) -> bool:
		"""Frappe's HTTP gates, in its order. True when it already answered."""
		fail = _FAIL
		if fail in ("401", "403", "404", "406"):
			status = int(fail)
			text = {401: "Authentication required", 403: "Your roles do not allow MCP access"}.get(status)
			body = (
				{"jsonrpc": "2.0", "error": {"code": -32600, "message": text}, "id": None} if text else None
			)
			self._send(status, body)  # a 404 or 406 here has no JSON-RPC body worth parsing
			return True
		header = self.headers.get("MCP-Protocol-Version")
		unsupported = header is not None and header not in (LEGACY_VERSION, LATEST_VERSION)
		if unsupported or (fail == "version" and message.get("method") != "initialize"):
			error = {
				"code": -32022,
				"message": "Unsupported MCP protocol version",
				"data": {"supported": [LATEST_VERSION, LEGACY_VERSION], "requested": header},
			}
			self._send(400, {"jsonrpc": "2.0", "error": error, "id": message.get("id")})
			return True
		return False

	def do_POST(self):
		message = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
		if SHAPE == "frappe" and self._frappe_gate(message):
			return
		if "id" not in message:  # a notification
			return self._send(202)
		CALLS.append(message["method"])
		version = self.headers.get("MCP-Protocol-Version") or LEGACY_VERSION
		result, error = _handle(message["method"], message.get("params") or {}, version)
		reply = {"jsonrpc": "2.0", "id": message["id"]}
		reply.update({"error": error} if error else {"result": result})
		# Frappe's McpError carries an HTTP status (400 by default): a JSON-RPC error is not a 200.
		failed_status = 500 if error and error["code"] == -32603 else 400
		self._send(failed_status if error and SHAPE == "frappe" else 200, reply)


def main(port: int) -> None:
	ThreadingHTTPServer(("127.0.0.1", port), _Handler).serve_forever()


if __name__ == "__main__":
	main(int(sys.argv[1]))
