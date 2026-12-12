"""E2B cloud sandbox provider (T01-PR15).

One E2B sandbox per run: create -> execute code -> always kill. The HTTP layer is
injectable (``http=``) so contract tests replay recorded fixtures and CI never
touches the network. Vendor API surface used (pinned by ``API_VERSION``):

  control plane  POST   {api}/sandboxes            create (templateID, timeout, metadata)
                 DELETE {api}/sandboxes/{id}       kill
                 GET    {api}/sandboxes?metadata=  list (cancel/cleanup by run id)
  data plane     POST   {sandbox_url}/execute      NDJSON stream of code-interpreter events

Security:
  * Profile ``network_policy`` (Network Access Policy) is NOT enforceable inside an
    E2B sandbox, so a profile that sets one is refused (``ProviderError``), never
    silently ignored. Egress is governed by the E2B template/provider only.
  * The API key lives in site config / the secrets layer, is sent only as a request
    header to E2B, and is never placed in the sandbox environment. Frappe
    capabilities cannot be brokered (``needs_broker`` is refused).
  * ``cost_limit`` (USD) is a hard cap: the execution deadline is clamped to what the
    limit buys, the sandbox is killed on breach, and the cost is reported.

Site config: ``huf_e2b_provider_enabled`` (1 to allow), ``huf_e2b_api_key``,
``huf_e2b_api_url`` (default https://api.e2b.dev), ``huf_e2b_template_allowlist``.

Profile ``provider_config`` JSON (all optional): template, cpu, memory_mb,
storage_mb, idle_timeout_s, persistence (bool, only "false" supported), cost_limit,
cost_per_second.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request

from huf.ai.runtime.providers.base import (
	Capabilities,
	ProviderError,
	ProviderUnavailable,
	SandboxProvider,
	SandboxRequest,
)

API_VERSION = "2026-01"
DEFAULT_API_URL = "https://api.e2b.dev"
DEFAULT_TEMPLATE = "code-interpreter-v1"
EXEC_PORT = 49999
DEFAULT_WALL_S = 30
DEFAULT_MAX_OUTPUT = 100_000
# Conservative default price (USD per sandbox-second); override via provider_config.
DEFAULT_COST_PER_SECOND = 0.000028
METADATA_KEY = "huf_run"
CONFIG_KEYS = {
	"template", "cpu", "memory_mb", "storage_mb", "idle_timeout_s",
	"persistence", "cost_limit", "cost_per_second",
}
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_TEMPLATE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class CostLimitExceeded(ProviderError):
	pass


def _conf(key: str, default=None):
	try:
		import frappe

		value = frappe.conf.get(key)
	except Exception:  # noqa: BLE001 - no site context
		return default
	return default if value is None else value


def provider_enabled() -> bool:
	try:
		return bool(int(_conf("huf_e2b_provider_enabled", 0) or 0))
	except (TypeError, ValueError):
		return False


def parse_config(raw) -> dict:
	"""Validate a profile ``provider_config`` (JSON string or dict). Raises ``ProviderError``."""
	if not raw:
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as exc:
			raise ProviderError("provider_config must be valid JSON.") from exc
	if not isinstance(raw, dict):
		raise ProviderError("provider_config must be a JSON object.")
	unknown = set(raw) - CONFIG_KEYS
	if unknown:
		raise ProviderError(f"Unknown provider_config keys: {sorted(unknown)}")
	cfg = dict(raw)
	if "template" in cfg and not (isinstance(cfg["template"], str) and _TEMPLATE_RE.fullmatch(cfg["template"])):
		raise ProviderError("Invalid E2B template name.")
	for key in ("cpu", "memory_mb", "storage_mb", "idle_timeout_s"):
		if key in cfg and (isinstance(cfg[key], bool) or not isinstance(cfg[key], int) or cfg[key] <= 0):
			raise ProviderError(f"provider_config.{key} must be a positive integer.")
	for key in ("cost_limit", "cost_per_second"):
		if key in cfg and (isinstance(cfg[key], bool) or not isinstance(cfg[key], (int, float)) or cfg[key] <= 0):
			raise ProviderError(f"provider_config.{key} must be a positive number.")
	if cfg.get("persistence"):
		raise ProviderError("Persistent E2B sandboxes are not supported; sandboxes are killed after each run.")
	return cfg


def validate_profile(provider_config, network_policy=None) -> dict:
	"""Profile-save check: config is valid and no unenforceable network policy is required."""
	if network_policy:
		raise ProviderError(
			"E2B cannot enforce a Network Access Policy inside the sandbox; "
			"clear the profile's network policy (egress is governed by the E2B template)."
		)
	return parse_config(provider_config)


def _validate_run_id(run_id: str) -> str:
	if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
		raise ProviderError("Invalid run id.")
	return run_id


def default_http(method: str, url: str, headers: dict, body, timeout: float):
	"""``(status, text)``; network failures raise ``ProviderUnavailable``/``TimeoutError``."""
	data = json.dumps(body).encode() if body is not None else None
	req = urllib.request.Request(url, data=data, method=method, headers=headers)
	try:
		with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https only, see _base_url
			return resp.status, resp.read().decode("utf-8", "replace")
	except urllib.error.HTTPError as exc:
		return exc.code, exc.read().decode("utf-8", "replace")
	except TimeoutError:
		raise
	except OSError as exc:
		if "timed out" in str(exc):
			raise TimeoutError(str(exc)) from exc
		raise ProviderUnavailable(f"E2B unreachable: {exc}") from exc


class E2BProvider(SandboxProvider):
	name = "e2b"

	def __init__(self, http=None, clock=time.monotonic):
		self._http = http or default_http
		self._clock = clock
		self._sandboxes: dict[str, str] = {}
		self._lock = threading.Lock()

	# -- config -----------------------------------------------------------
	def prepare(self) -> None:
		if not provider_enabled():
			raise ProviderError("e2b provider is disabled (huf_e2b_provider_enabled=0).")
		if not self._api_key():
			raise ProviderError("e2b provider has no API key configured (huf_e2b_api_key).")

	@staticmethod
	def _api_key() -> str | None:
		key = _conf("huf_e2b_api_key")
		return key if isinstance(key, str) and key else None

	@staticmethod
	def _base_url() -> str:
		url = str(_conf("huf_e2b_api_url", DEFAULT_API_URL)).rstrip("/")
		if not url.startswith("https://"):
			raise ProviderError("huf_e2b_api_url must be https.")
		return url

	def _headers(self) -> dict:
		return {"X-API-Key": self._api_key() or "", "Content-Type": "application/json"}

	def _call(self, method, path, body=None, timeout=20.0, base=None):
		status, text = self._http(method, (base or self._base_url()) + path, self._headers(), body, timeout)
		return status, text

	# -- lifecycle --------------------------------------------------------
	def _create(self, request: SandboxRequest, cfg: dict) -> str:
		template = cfg.get("template") or DEFAULT_TEMPLATE
		allow = _conf("huf_e2b_template_allowlist", None)
		if allow and template not in allow:
			raise ProviderError(f"E2B template {template!r} is not allowlisted.")
		wall = int((request.limits or {}).get("max_wall_time_s") or DEFAULT_WALL_S)
		body = {
			"templateID": template,
			"timeout": int(cfg.get("idle_timeout_s") or wall + 30),
			"metadata": {METADATA_KEY: request.run_id},
			"secure": True,
		}
		for src, dst in (("cpu", "cpuCount"), ("memory_mb", "memoryMB"), ("storage_mb", "diskSizeMB")):
			if cfg.get(src):
				body[dst] = cfg[src]
		status, text = self._call("POST", "/sandboxes", body)
		if status >= 400:
			raise ProviderError(f"E2B sandbox create failed (HTTP {status}).")
		try:
			sid = json.loads(text)["sandboxID"]
		except (ValueError, KeyError, TypeError) as exc:
			raise ProviderError("E2B sandbox create returned an unexpected response.") from exc
		if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid):
			raise ProviderError("E2B returned an invalid sandbox id.")
		with self._lock:
			self._sandboxes[request.run_id] = sid
		return sid

	def _kill(self, sandbox_id: str) -> bool:
		try:
			status, _ = self._call("DELETE", f"/sandboxes/{sandbox_id}")
		except (ProviderError, TimeoutError):
			return False
		return status in (200, 204, 404)

	def _find_by_run(self, run_id: str) -> list[str]:
		status, text = self._call("GET", f"/sandboxes?metadata={METADATA_KEY}%3D{run_id}")
		if status >= 400:
			return []
		try:
			rows = json.loads(text)
		except ValueError:
			return []
		return [r["sandboxID"] for r in rows if isinstance(r, dict) and r.get("sandboxID")]

	def cancel(self, run_id: str) -> bool:
		_validate_run_id(run_id)
		with self._lock:
			ids = {self._sandboxes.pop(run_id, None)} - {None}
		try:
			ids |= set(self._find_by_run(run_id))
		except (ProviderError, TimeoutError):
			pass
		return all([self._kill(i) for i in ids]) if ids else True

	def cleanup(self, run_id: str) -> None:
		try:
			self.cancel(run_id)
		except ProviderError:
			pass

	# -- execution --------------------------------------------------------
	@staticmethod
	def _parse_events(text: str, max_out: int) -> dict:
		out, err, error = [], [], None
		for line in text.splitlines():
			line = line.strip()
			if not line:
				continue
			try:
				ev = json.loads(line)
			except ValueError:
				continue
			kind = ev.get("type")
			if kind == "stdout":
				out.append(str(ev.get("text", "")))
			elif kind == "stderr":
				err.append(str(ev.get("text", "")))
			elif kind == "error":
				error = f"{ev.get('name', 'Error')}: {ev.get('value', '')}"
				if ev.get("traceback"):
					err.append(str(ev["traceback"]))
		stdout = "".join(out)
		raw = stdout.encode("utf-8", "replace")
		truncated = len(raw) > max_out
		if truncated:
			stdout = raw[:max_out].decode("utf-8", "ignore")
		if error:
			err.append(error)
		return {"stdout": stdout, "stderr": "".join(err)[-60000:], "error": error, "truncated": truncated}

	def run(self, request: SandboxRequest):
		from huf.ai.tools.execution_sandbox import ExecutionResult

		if request.needs_broker:
			raise ProviderError("e2b cannot broker Frappe capabilities; profile must have none.")
		if request.network_policy:
			raise ProviderError("e2b cannot enforce a Network Access Policy; refusing to run.")
		self.prepare()
		_validate_run_id(request.run_id)
		cfg = parse_config(request.provider_config)
		limits = request.limits or {}
		wall = int(limits.get("max_wall_time_s") or DEFAULT_WALL_S)
		max_out = int(limits.get("max_output_bytes") or DEFAULT_MAX_OUTPUT)
		rate = float(cfg.get("cost_per_second") or DEFAULT_COST_PER_SECOND)
		cost_limit = cfg.get("cost_limit")
		deadline = float(wall)
		cost_bound = False
		if cost_limit:
			affordable = float(cost_limit) / rate
			if affordable < deadline:
				deadline, cost_bound = affordable, True
		start = self._clock()
		sandbox_id = self._create(request, cfg)
		timed_out = False
		parsed = {"stdout": "", "stderr": "", "error": None, "truncated": False}
		try:
			try:
				status, text = self._call(
					"POST", "/execute", {"code": request.code, "language": "python"},
					timeout=max(deadline, 0.1),
					base=f"https://{EXEC_PORT}-{sandbox_id}.e2b.app",
				)
				if status >= 400:
					raise ProviderError(f"E2B execute failed (HTTP {status}).")
				parsed = self._parse_events(text, max_out)
			except TimeoutError:
				timed_out = True
		finally:
			killed = self._kill(sandbox_id)
			with self._lock:
				self._sandboxes.pop(request.run_id, None)
		wall_s = max(self._clock() - start, 0.0)
		cost = round(wall_s * rate, 8)
		if timed_out and cost_bound:
			status_name, hit = "Killed", True
			parsed["stderr"] = f"cost_limit {cost_limit} USD reached; sandbox killed."
		elif timed_out:
			status_name, hit = "Timeout", True
		elif parsed["error"]:
			status_name, hit = "Error", False
		else:
			status_name, hit = "Ok", False
		if not killed:
			parsed["stderr"] += "\n[huf] warning: sandbox kill was not confirmed; cleanup retried by run id."
		result = ExecutionResult(
			exit_status=status_name,
			stdout=parsed["stdout"],
			stderr=parsed["stderr"],
			cpu_s=0.0,
			wall_s=wall_s,
			mem_mb_peak=None,
			output_bytes=len(parsed["stdout"].encode("utf-8", "replace")),
			limits_hit=hit,
			output_truncated=parsed["truncated"],
		)
		result.cost_usd = cost  # run accounting; ExecutionResult has no slot, attached dynamically
		return result

	def describe_capabilities(self) -> Capabilities:
		return Capabilities(
			name=self.name,
			max_tier="Untrusted",
			network_isolation=False,
			filesystem_isolation=True,
			supports_broker=False,
			supports_cancel=True,
			runtimes=("python",),
			notes="E2B cloud microVM sandbox; Network Access Policy is not enforceable (profiles requiring it are refused).",
		)
