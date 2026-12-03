"""JavaScript Flow-step support for ``huf.ai.tools.code_execution`` (T05-PR14)."""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.tools.execution_sandbox import ExecutionResult

def _is_js_enabled() -> bool:
	"""Read the site switch ``huf_js_execution_enabled`` for JavaScript Flow steps (default off)."""
	val = frappe.conf.get("huf_js_execution_enabled")
	if isinstance(val, bool):
		return val
	if val is None:
		return False
	if isinstance(val, (int, float)):
		return bool(val)
	return str(val).strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# JavaScript (Flow steps only, T05-PR14): node inside the hardened docker_local container
# ---------------------------------------------------------------------------

LANGUAGE_JAVASCRIPT = "javascript"
#: Image the JavaScript step runs in; it must also be listed in ``huf_docker_image_allowlist``.
DEFAULT_JS_IMAGE = "node:22-alpine"
JS_COMMAND = ("node", "--disallow-code-generation-from-strings", "-")
_JS_RESULT_MARKER = "__HUF_JS_RESULT__"


def js_image() -> str:
	return str(frappe.conf.get("huf_js_docker_image") or DEFAULT_JS_IMAGE)


def build_js_program(code: str, inputs: dict | None, marker: str) -> str:
	"""Wrap a step's JavaScript so it receives ``inputs`` and hands back ``result``.

	``inputs`` is embedded as a JSON string literal (``json.dumps`` twice, ASCII only) and parsed, so it
	stays data. The code runs as the body of an async function: it may ``await``, set ``result`` or
	``return`` a value. The value is printed last, as one marker line, then the process exits.
	"""
	payload = json.dumps(json.dumps(inputs or {}, default=str))
	return (
		'"use strict";\n'
		f"const inputs = Object.freeze(JSON.parse({payload}));\n"
		"let result = null;\n"
		"(async () => {\n"
		"const __huf_returned = await (async () => {\n"
		f"{code}\n"
		"})();\n"
		"if (__huf_returned !== undefined) result = __huf_returned;\n"
		"})().then(() => {\n"
		"let text;\n"
		"try { text = JSON.stringify(result === undefined ? null : result); }\n"
		'catch (e) { console.error("TypeError: result is not JSON serializable"); process.exit(1); }\n'
		f'process.stdout.write("\\n{marker}" + (text === undefined ? "null" : text) + "\\n");\n'
		"process.exit(0);\n"
		"}, (e) => { console.error(e && e.name ? e.name + \": \" + e.message : String(e)); process.exit(1); });\n"
	)


def split_js_output(stdout: str, marker: str) -> tuple[str, Any, bool]:
	"""``(stdout_without_marker, result, found)`` from the container's stdout."""
	text = stdout or ""
	index = text.rfind("\n" + marker)
	if index < 0:
		return text, None, False
	line = text[index + 1 + len(marker):].split("\n", 1)[0]
	try:
		value = json.loads(line)
	except ValueError:
		return text[:index], None, False
	return text[:index], value, True


def _run_js(run_id: str, code: str, snapshot: dict, limits: dict, inputs: dict | None) -> ExecutionResult:
	"""Run a JavaScript step in docker_local; fails closed (no other provider, no broker)."""
	from uuid import uuid4

	from huf.ai.runtime.providers import ProviderError, SandboxRequest
	from huf.ai.runtime.providers.docker_local import DockerLocalProvider

	if not _is_js_enabled():
		raise ProviderError("JavaScript code is turned off on this server.")
	if (snapshot or {}).get("provider") != "docker_local":
		raise ProviderError("A JavaScript step needs the docker_local provider.")
	marker = f"{_JS_RESULT_MARKER}{uuid4().hex}:"
	request = SandboxRequest(
		run_id=run_id.replace(" ", "-"),
		code=build_js_program(code, inputs, marker),
		limits=limits,
		network_policy=snapshot.get("network_policy"),
		needs_broker=bool(snapshot.get("permissions")),
		image=js_image(),
	)
	result = DockerLocalProvider(command=JS_COMMAND).run(request)
	stdout, value, found = split_js_output(result.stdout, marker)
	result.stdout = stdout
	result.result = value
	if result.exit_status == "Ok" and not found:
		result.result_truncated = bool(result.output_truncated)
		if not result.output_truncated:
			result.exit_status = "Error"
			result.stderr = (result.stderr or "") + "\nError: the code ended without handing back a result."
	return result
