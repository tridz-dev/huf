"""Headless executor ops (T01-PR12). Stdlib only; never imports ``frappe``.

Same op vocabulary as the Desktop protocol (``huf/ai/runtime/core/ops.py``; a test keeps the
two in sync) so the server projects one capability model. Every op is confined to one workspace
root: absolute paths, ``..`` and symlink escapes are refused. Output of untrusted ops carries the
Desktop untrusted-content marking.

Implemented: fs.*, exec.run, mcp.call, browser.screenshot, artifact.upload/download.
Deferred (T01 follow-up): skills sync, ``--display`` virtual display, background processes.
"""

from __future__ import annotations

from .schema import (
	DEFERRED_OPS,
	IMPLEMENTED_OPS,
	UNTRUSTED_NOTE,
	UNTRUSTED_OPS,
	OpError,
)
from .workspace import Workspace


class Executor:
	"""Dispatches one op against one confined workspace."""

	def __init__(self, workspace: str, *, mcp_servers: dict | None = None, allow_private_urls=False):
		from . import artifact, browser, exec_ops, fs, mcp

		self.ws = Workspace(workspace)
		self.mcp_servers = mcp_servers or {}
		self.allow_private_urls = allow_private_urls
		self._handlers = {
			"ws.info": fs.ws_info,
			"fs.list": fs.list_dir,
			"fs.read": fs.read,
			"fs.search": fs.search,
			"fs.write": fs.write,
			"fs.edit": fs.edit,
			"fs.mkdir": fs.mkdir,
			"fs.move": fs.move,
			"fs.trash": fs.trash,
			"exec.run": exec_ops.run,
			"mcp.call": mcp.call,
			"browser.screenshot": browser.screenshot,
			"artifact.upload": artifact.upload,
			"artifact.download": artifact.download,
		}

	def capabilities(self) -> dict:
		return {"executor": "headless", "ops": sorted(IMPLEMENTED_OPS)}

	def describe(self) -> dict:
		return {
			"implemented": sorted(IMPLEMENTED_OPS),
			"deferred": sorted(DEFERRED_OPS),
			"workspace": self.ws.label,
		}

	def run(self, op: str, params: dict | None = None) -> dict:
		"""Return ``{"ok": True, "result": ...}`` or ``{"ok": False, "error": code, "message": ...}``."""
		params = params if isinstance(params, dict) else {}
		if op in DEFERRED_OPS:
			return {"ok": False, "error": "deferred", "message": f"{op} is not implemented on headless yet"}
		handler = self._handlers.get(op)
		if handler is None:
			return {"ok": False, "error": "unknown_op", "message": f"unknown op {op!r}"}
		try:
			result = handler(self, params)
		except OpError as exc:
			return {"ok": False, "error": exc.code, "message": str(exc)}
		except Exception as exc:  # noqa: BLE001
			return {"ok": False, "error": "internal", "message": f"{type(exc).__name__}: {exc}"}
		out = {"ok": True, "result": result}
		if op in UNTRUSTED_OPS:
			out["untrusted"] = True
			out["note"] = UNTRUSTED_NOTE
		return out
