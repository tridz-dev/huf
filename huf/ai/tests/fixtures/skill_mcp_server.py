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
                percent-encoded paths. A request without ``MCP-Protocol-Version`` (or with an empty one)
                is legacy (2025-11-25) and has ``ttlMs`` and ``cacheScope`` stripped. ``2026-07-28``
                keeps them, adds ``resultType`` and ``_meta`` to every result and is validated the way
                ``transport.py`` does it (``_meta`` version and client capabilities, ``Mcp-Method`` and
                ``Mcp-Name`` headers, ``-32020``/``-32602``); any other value is HTTP 400 with JSON-RPC
                ``-32022``. Error texts and HTTP statuses follow ``frappe/mcp``: an unknown method is
                HTTP 404, bad parameters ``-32602``, GET is 405 with ``Allow: POST`` and a JSON-RPC body,
                ``initialize`` answers with ``instructions``, MIME types come from ``mimetypes``.
                Not copied: ``tools/*``, ``server/discover``, the 415 and Origin gates, base64 ``Mcp-Name``.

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
import mimetypes
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit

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
FRAPPE_APPS = ("frappe", "fxapp")
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
SERVER_INFO = {"name": "frappe_fixture", "version": "16.64.0"}
FRAPPE_FILES: dict[str, bytes] = {}  # "app/skill/path" -> content
FRAPPE_FRONT: dict[str, dict] = {}  # "app/skill/SKILL.md" -> frontmatter (the object the entry carries)
_FAIL = os.environ.get("SKILL_MCP_FAIL", "")


class McpError(Exception):
	"""A protocol error with the HTTP status Frappe puts it on (400 unless said otherwise)."""

	def __init__(self, code: int, message: str, status: int = 400, data: dict | None = None):
		super().__init__(message)
		self.code, self.status, self.data = code, status, data

	def body(self, request_id, version: str) -> dict:
		error = {"code": self.code, "message": str(self)}
		if self.data is not None:
			error["data"] = self.data
		reply = {"jsonrpc": "2.0", "error": error}
		if request_id is not None or version == LEGACY_VERSION:
			reply["id"] = request_id
		return reply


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
	# A file whose name starts with a dot is hidden: not listed, not readable.
	FRAPPE_FILES["fxapp/fx-notes/references/.secret.md"] = b"# Hidden\n"


def _frappe_uri(path: str) -> str:
	return "skill://" + quote(path, safe="/")


def _mime_type(path: str) -> str:
	"""``mime_type`` of ``frappe/mcp/skills.py``."""
	name = path.rsplit("/", 1)[-1]
	if name.lower().endswith(".md"):
		return "text/markdown"
	return mimetypes.guess_type(name)[0] or "application/octet-stream"


def _hidden(path: str) -> bool:
	return any(part.startswith(".") for part in path.split("/"))


def _frappe_location(uri) -> str:
	"""``SkillCatalog.location``: the catalog path ``app/relative`` of a canonical URI, else ``McpError``."""
	if not isinstance(uri, str):
		raise McpError(-32602, "A skill URI is required")
	try:
		parsed = urlsplit(uri)
		path = unquote(parsed.path, errors="strict")
	except ValueError:
		raise McpError(-32602, "Invalid skill URI") from None
	parts = path.removeprefix("/").split("/") if path else []
	if (
		parsed.scheme != "skill"
		or parsed.netloc not in FRAPPE_APPS
		or parsed.query
		or parsed.fragment
		or any(part in ("", ".", "..") or "\x00" in part for part in parts)
	):
		raise McpError(-32602, "Invalid skill URI")
	relative = "/".join(parts)
	if _hidden(relative):
		raise McpError(-32602, "Unknown skill resource")
	if _frappe_uri(f"{parsed.netloc}/{relative}" if relative else parsed.netloc) != uri:
		raise McpError(-32602, "Skill URI must use its canonical encoding")
	return f"{parsed.netloc}/{relative}" if relative else parsed.netloc


def _visible_files() -> list[str]:
	return sorted(p for p in FRAPPE_FILES if not _hidden(p))


def _owner(directory: str) -> str | None:
	"""The nearest skill folder at or above ``directory`` that holds a SKILL.md (``SkillCatalog.owner``)."""
	parts = directory.split("/")
	for length in range(2, len(parts) + 1):  # the first part is the app
		candidate = "/".join(parts[:length])
		if f"{candidate}/SKILL.md" in FRAPPE_FILES:
			return candidate
	return None


def _frappe_cache() -> dict:
	return {"ttlMs": 300000, "cacheScope": "private"}


def _frappe_entry(skill_md_path: str) -> dict:
	"""The ``skills/list`` entry; ``McpError`` ``Invalid app skill`` for a skill Frappe would drop."""
	front = FRAPPE_FRONT[skill_md_path]
	if front["name"] != skill_md_path.rsplit("/", 2)[-2]:
		raise McpError(-32602, "Invalid app skill: skill name must match its directory")
	root = skill_md_path.rsplit("/", 1)[0] + "/"
	lie = os.environ.get("SKILL_MCP_LIE_SIZE") == "1" and skill_md_path == "fxapp/fx-notes/SKILL.md"
	resources = []
	for path in (p for p in _visible_files() if p.startswith(root)):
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


def _frappe_page(items: list[dict], field: str, cursor, scope: str) -> dict:
	"""``page`` of ``frappe/mcp/skills.py``: sorted by URI, 50 a page, cursor ``base64(scope\\nlast uri)``."""
	items = sorted(items, key=lambda item: item["uri"])
	start = 0
	if cursor is not None:
		try:
			prefix, after = base64.b64decode(cursor, validate=True).decode("utf-8").split("\n", 1)
			if prefix != scope:
				raise ValueError
			start = [item["uri"] for item in items].index(after) + 1
		except (ValueError, TypeError):  # binascii.Error is a ValueError
			raise McpError(-32602, "Invalid pagination cursor") from None
	result = {field: items[start : start + FRAPPE_PAGE_SIZE], **_frappe_cache()}
	if start + FRAPPE_PAGE_SIZE < len(items):
		result["nextCursor"] = base64.b64encode(f"{scope}\n{result[field][-1]['uri']}".encode()).decode()
	return result


def _frappe_metadata(path: str, is_directory: bool) -> dict:
	row = {"uri": _frappe_uri(path), "name": path.rsplit("/", 1)[-1]}
	row["mimeType"] = "inode/directory" if is_directory else _mime_type(path)
	if not is_directory and row["name"] == "SKILL.md" and path in FRAPPE_FRONT:
		row.update(name=FRAPPE_FRONT[path]["name"], description=FRAPPE_FRONT[path]["description"])
	return row


def _frappe_list(params: dict) -> dict:
	if (
		os.environ.get("SKILL_MCP_BREAK_LIST") == "1"
	):  # a server without skills/list: its unknown-method answer
		raise McpError(-32601, "Unknown MCP method: skills/list", status=404)
	paths = [p for p in _visible_files() if p.endswith("/SKILL.md") and p.count("/") >= 2]
	result = _frappe_page(
		[{"uri": _frappe_uri(p)} for p in paths], "skills", params.get("cursor"), "skills/list"
	)
	by_uri = {_frappe_uri(p): p for p in paths}
	skills = []
	for item in result["skills"]:
		try:
			skills.append(_frappe_entry(by_uri[item["uri"]]))
		except McpError:  # an invalid skill took its slot in the page and is dropped
			continue
	return {**result, "skills": skills}


def _frappe_get(params: dict) -> dict:
	path = _frappe_location(params.get("uri"))
	if not path.endswith("/SKILL.md") or path.count("/") < 2:
		raise McpError(-32602, "Expected a skill's SKILL.md URI")
	if path not in FRAPPE_FRONT:
		raise McpError(-32602, "Unknown skill resource")
	return {"skill": _frappe_entry(path), **_frappe_cache()}


def _frappe_read(params: dict) -> dict:
	path = _frappe_location(params.get("uri"))
	if path not in FRAPPE_FILES or not _owner(path.rsplit("/", 1)[0]):
		raise McpError(-32602, "Unknown skill resource")
	raw = FRAPPE_FILES[path]
	row = {"uri": params["uri"], "mimeType": _mime_type(path)}
	try:
		row["text"] = raw.decode()
	except UnicodeDecodeError:
		row["blob"] = base64.b64encode(raw).decode()
	return {"contents": [row], **_frappe_cache()}


def _frappe_directory(params: dict) -> dict:
	path = _frappe_location(params.get("uri"))
	prefix = path + "/"
	below = [p[len(prefix) :] for p in _visible_files() if p.startswith(prefix)]
	if not below:
		raise McpError(-32602, "Unknown skill directory")
	if _owner(path):  # inside a skill: everything that is directly below
		children = {name.split("/", 1)[0]: "/" in name for name in below}
	else:  # outside a skill: only the folders that lead to a skill
		children = {
			name.split("/", 1)[0]: True
			for name in below
			if name.endswith("/SKILL.md") and name.count("/") >= 2
		}
		if not children:
			raise McpError(-32602, "Unknown skill directory")
	rows = [_frappe_metadata(prefix + name, is_dir) for name, is_dir in children.items()]
	return _frappe_page(rows, "resources", params.get("cursor"), params["uri"])


def _frappe_initialize(params: dict) -> dict:
	identity = params.get("clientInfo")
	if (
		not isinstance(params.get("protocolVersion"), str)
		or not isinstance(params.get("capabilities"), dict)
		or not (
			isinstance(identity, dict) and all(isinstance(identity.get(k), str) for k in ("name", "version"))
		)
	):
		raise McpError(-32602, "initialize requires protocolVersion, capabilities and clientInfo")
	return {
		"protocolVersion": LEGACY_VERSION,  # modern revisions cannot be negotiated through this handshake
		"capabilities": {
			"tools": {"listChanged": False},
			"resources": {},
			"extensions": {SKILLS_EXTENSION: {"directoryRead": True}},
		},
		"serverInfo": SERVER_INFO,
		"instructions": "This is a Frappe Framework site at frappe-fixture.localhost.\nInstalled apps:\n- Frappe (frappe)",
	}


def _frappe_handle(method: str, params: dict, version: str) -> dict:
	"""``server.dispatch``: the result of ``method`` or ``McpError``."""
	if method == "initialize" and version == LEGACY_VERSION:
		return _frappe_initialize(params)
	handlers = {
		"ping": lambda _p: {},
		"resources/list": lambda _p: {"resources": []},
		"skills/list": _frappe_list,
		"skills/get": _frappe_get,
		"resources/read": _frappe_read,
		"resources/directory/read": _frappe_directory,
	}
	if method not in handlers:
		raise McpError(-32601, f"Unknown MCP method: {method}", status=404)
	return handlers[method](params)


def _frappe_envelope(request_id, result: dict, version: str) -> dict:
	"""``result_envelope``: 2026-07-28 adds ``resultType`` and ``_meta``; the legacy revision drops the cache fields."""
	if version == LATEST_VERSION:
		result = {
			**result,
			"resultType": "complete",
			"_meta": {**result.get("_meta", {}), META_SERVER: SERVER_INFO},
		}
	else:
		result = {k: v for k, v in result.items() if k not in ("ttlMs", "cacheScope")}
	return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _frappe_version(headers, params: dict) -> str:
	"""``request_version``: a missing or empty header is the legacy revision."""
	version = headers.get("MCP-Protocol-Version")
	meta = params.get("_meta", {})
	if not version:
		if isinstance(meta, dict) and meta.get(META_VERSION) == LATEST_VERSION:
			raise McpError(-32020, "MCP-Protocol-Version header is required")
		return LEGACY_VERSION
	if version not in (LATEST_VERSION, LEGACY_VERSION):
		data = {"supported": [LATEST_VERSION, LEGACY_VERSION], "requested": version}
		raise McpError(-32022, "Unsupported MCP protocol version", data=data)
	return version


def _frappe_check_latest(headers, payload: dict, params: dict) -> None:
	"""``check_headers`` and ``check_metadata``."""
	meta = params.get("_meta")
	if not isinstance(meta, dict) or headers.get("MCP-Protocol-Version") != meta.get(META_VERSION):
		raise McpError(-32020, "Protocol version header must match request metadata")
	if headers.get("Mcp-Method") != payload["method"]:
		raise McpError(-32020, "Mcp-Method header must match method")
	field = {"tools/call": "name", "resources/read": "uri"}.get(payload["method"])
	if field and (field not in params or headers.get("Mcp-Name") != params[field]):
		raise McpError(-32020, f"Mcp-Name header must match {field}")
	if not isinstance(meta.get(META_CAPABILITIES), dict):
		raise McpError(-32602, "Client capabilities must be provided as an object")


def _frappe_parse(raw: bytes) -> dict:
	try:
		payload = json.loads(raw)
	except ValueError:
		raise McpError(-32700, "Body is not valid JSON") from None
	if (
		not isinstance(payload, dict)
		or payload.get("jsonrpc") != "2.0"
		or not isinstance(payload.get("method"), str)
		or not isinstance(payload.get("params", {}), dict)
		or "result" in payload
		or "error" in payload
	):
		raise McpError(-32600, "Body must be one JSON-RPC request or notification")
	if "id" in payload and type(payload["id"]) not in (str, int):
		raise McpError(-32600, "Request id must be a string or integer")
	return payload


if os.environ.get("SKILL_MCP_SHAPE") == "frappe":
	_build_frappe_catalog()


def _handle(method: str, params: dict, version: str = LEGACY_VERSION):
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

	def _send(self, status: int, payload=None, headers: dict | None = None):
		body = b"" if payload is None else json.dumps(payload).encode()
		self.send_response(status)
		if body:
			self.send_header("Content-Type", "application/json")
		for key, value in (headers or {}).items():
			self.send_header(key, value)
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def _send_error(self, error: McpError, request_id=None, version: str = LEGACY_VERSION):
		headers = {"Allow": "POST"} if error.status == 405 else None
		self._send(error.status, error.body(request_id, version), headers)

	def do_GET(self):
		if self.path == "/_calls":
			return self._send(200, CALLS)
		if SHAPE == "frappe":  # Frappe: POST only, with an Allow header and a JSON-RPC body
			return self._send_error(McpError(-32600, "Only POST is supported", status=405))
		self._send(405)  # no server-initiated SSE stream

	def do_DELETE(self):
		self._send(200)

	def _frappe_gate(self) -> bool:
		"""The HTTP gates ``SKILL_MCP_FAIL`` asks for, as Frappe answers them. True when already answered."""
		if _FAIL == "401":
			self._send_error(McpError(-32600, "Authentication required", status=401))
		elif _FAIL == "403":
			self._send_error(McpError(-32600, "Your roles do not allow MCP access", status=403))
		elif _FAIL == "404":
			self._send(404)  # MCP is switched off: werkzeug's NotFound page, not JSON-RPC
		elif _FAIL == "406":
			self._send_error(McpError(-32600, "Accept must allow application/json", status=406))
		else:
			return False
		return True

	def _post_frappe(self, raw: bytes):
		"""``handle_request`` of ``frappe/mcp/transport.py`` for the frappe shape."""
		request_id, version = None, LEGACY_VERSION
		try:
			if self._frappe_gate():
				return
			payload = _frappe_parse(raw)
			request_id, params = payload.get("id"), payload.get("params", {})
			version = _frappe_version(self.headers, params)
			if _FAIL == "version" and payload["method"] != "initialize":
				raise McpError(
					-32022,
					"Unsupported MCP protocol version",
					data={
						"supported": [LATEST_VERSION, LEGACY_VERSION],
						"requested": self.headers.get("MCP-Protocol-Version"),
					},
				)
			if version == LATEST_VERSION:
				_frappe_check_latest(self.headers, payload, params)
			if "id" not in payload:  # a notification never gets a JSON-RPC response
				return self._send(202)
			CALLS.append(payload["method"])
			result = _frappe_handle(payload["method"], params, version)
		except McpError as error:
			return self._send_error(error, request_id, version)
		self._send(200, _frappe_envelope(request_id, result, version))

	def do_POST(self):
		raw = self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"
		if SHAPE == "frappe":
			return self._post_frappe(raw)
		message = json.loads(raw)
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
