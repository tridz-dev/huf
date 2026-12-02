"""Optional OTLP exporter for ``Agent Trace Span`` rows (T03-PR6).

Off by default (``Agent Settings.otel_enabled``). Runs only in a background job
(``enqueue_export`` -> ``export_spans``), never in a request path, and never raises into callers.

* Dependencies (``opentelemetry-sdk``, ``opentelemetry-exporter-otlp-proto-http``) are an optional
  extra (``pip install huf[otel]``) imported lazily; without them the job is a logged no-op.
* Ids are stored W3C-sized, so exported ids equal stored ids (trace/span parity).
* Attribute names follow the OpenTelemetry GenAI semantic conventions (experimental): ``gen_ai.*``
  for model/usage/tool, ``huf.*`` for run/flow/node ids and anything else.
* Redaction: content is dropped unless ``otel_capture_content`` is on; ``redact_attrs`` is applied
  again at export time (defence in depth) and secrets never leave, even with capture on.
* Egress: the endpoint must be http(s) and resolve only to public addresses (loopback, RFC1918,
  link-local/cloud-metadata, reserved ranges are rejected). Header values are never logged.
* Delivery is at-least-once: ``exported_at`` is set only after a successful export; a failed batch
  stays pending and the job backs off exponentially.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import socket
import time
from datetime import datetime
from urllib.parse import urlparse

import frappe

from huf.ai.observability.redact import redact_attrs

DOCTYPE = "Agent Trace Span"
BATCH_SIZE = 500
MAX_BACKOFF_SECONDS = 3600
_BACKOFF_KEY = "huf_otel_export_backoff"
_LAG_KEY = "huf_otel_export_lag_seconds"
_METADATA_HOSTS = {"metadata.google.internal", "metadata", "instance-data"}

OPERATION_BY_KIND = {
	"llm_call": "chat",
	"agent_run": "invoke_agent",
	"tool_call": "execute_tool",
	"mcp_call": "execute_tool",
	"knowledge_retrieval": "retrieval",
}


LANGFUSE_HOST = "https://cloud.langfuse.com"
LANGFUSE_OTLP_PATH = "/api/public/otel/v1/traces"
LANGFUSE_TYPE_BY_OPERATION = {
	"chat": "generation",
	"invoke_agent": "agent",
	"execute_tool": "tool",
	"retrieval": "retriever",
}


class EndpointRejected(ValueError):
	"""The configured OTLP endpoint is not an allowed egress target."""


class OTelUnavailable(RuntimeError):
	"""The optional OpenTelemetry packages are not installed."""


# --- egress ----------------------------------------------------------------------------------


def _ip_blocked(addr: str) -> bool:
	ip = ipaddress.ip_address(addr.split("%")[0])
	if getattr(ip, "ipv4_mapped", None):
		ip = ip.ipv4_mapped
	return (
		ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
		or ip.is_unspecified or str(ip) == "169.254.169.254"
	)


def _resolve(host, port):
	return socket.getaddrinfo(host, port)


def validate_endpoint(url: str, resolver=None) -> str:
	"""Return ``url`` if it is a public http(s) endpoint, else raise ``EndpointRejected``."""
	try:
		parsed = urlparse((url or "").strip())
		host = (parsed.hostname or "").lower().strip("[]")
		parsed.port  # noqa: B018 - raises ValueError on a bad port
	except ValueError as exc:
		raise EndpointRejected("OTLP endpoint is not a valid URL") from exc
	if parsed.scheme not in ("http", "https") or not host:
		raise EndpointRejected("OTLP endpoint must be an http(s) URL")
	if parsed.username or parsed.password:
		raise EndpointRejected("OTLP endpoint must not embed credentials")
	if host == "localhost" or host.endswith((".localhost", ".local", ".internal")) or host in _METADATA_HOSTS:
		raise EndpointRejected("OTLP endpoint host is not allowed")
	try:
		addrs = [host] if _is_ip(host) else [ai[4][0] for ai in (resolver or _resolve)(host, None)]
	except OSError as exc:
		raise EndpointRejected("OTLP endpoint host does not resolve") from exc
	if not addrs or any(_ip_blocked(a) for a in addrs):
		raise EndpointRejected("OTLP endpoint resolves to a private, loopback or metadata address")
	return url.strip()


def _is_ip(host: str) -> bool:
	try:
		ipaddress.ip_address(host)
		return True
	except ValueError:
		return False


def parse_headers(raw: str | None) -> dict:
	"""``k=v,k2=v2`` (OTEL_EXPORTER_OTLP_HEADERS style) or a JSON object -> dict."""
	raw = (raw or "").strip()
	if not raw:
		return {}
	if raw.startswith("{"):
		try:
			data = json.loads(raw)
			return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
		except ValueError:
			return {}
	out = {}
	for part in raw.split(","):
		key, sep, value = part.partition("=")
		if sep and key.strip():
			out[key.strip()] = value.strip()
	return out


def mask_headers(headers: dict) -> dict:
	return {k: "***" for k in headers}


# --- Langfuse preset ---------------------------------------------------------------------------


def langfuse_preset(public_key: str, secret_key: str, host: str = LANGFUSE_HOST) -> dict:
	"""Agent Settings values that send spans to Langfuse's OTLP endpoint (no Langfuse SDK).

	Returns ``otel_enabled``, ``otel_endpoint`` and ``otel_headers`` (Basic auth built from the key
	pair). The header value is a secret: store it in the Password field only, never log it.
	"""
	pk, sk = (public_key or "").strip(), (secret_key or "").strip()
	if not pk.startswith("pk-lf-") or not sk.startswith("sk-lf-"):
		raise ValueError("Langfuse keys must be a pk-lf-... / sk-lf-... pair")
	base = (host or LANGFUSE_HOST).strip().rstrip("/")
	if not base.startswith("https://") or "@" in base:
		raise ValueError("Langfuse host must be an https URL without credentials")
	token = base64.b64encode(f"{pk}:{sk}".encode()).decode()
	return {
		"otel_enabled": 1,
		"otel_endpoint": base + LANGFUSE_OTLP_PATH,
		"otel_headers": f"Authorization=Basic {token}",
	}


def apply_langfuse_preset(public_key: str, secret_key: str, host: str = LANGFUSE_HOST) -> dict:
	"""Write the Langfuse preset into Agent Settings (run via ``bench execute``). Keys are never returned.

	The header value (which carries the key pair) is stored with ``set_encrypted_password``.
	"""
	values = langfuse_preset(public_key, secret_key, host)
	from frappe.utils.password import set_encrypted_password

	frappe.db.set_single_value("Agent Settings", "otel_enabled", 1)
	frappe.db.set_single_value("Agent Settings", "otel_endpoint", values["otel_endpoint"])
	set_encrypted_password("Agent Settings", "Agent Settings", values["otel_headers"], "otel_headers")
	frappe.db.commit()  # noqa: FBT003 - explicit operator action
	return {"status": "ok", "endpoint": values["otel_endpoint"], "headers": "***"}


def is_langfuse_endpoint(endpoint: str) -> bool:
	"""True when the endpoint is a Langfuse OTLP path, so Langfuse hints are added automatically."""
	parsed = urlparse((endpoint or "").strip())
	path = parsed.path.rstrip("/")
	return path.endswith("/api/public/otel/v1/traces") or path.endswith("/api/public/otel")


def langfuse_attributes(attrs: dict) -> dict:
	"""Optional ``langfuse.*`` hints layered on top of ``map_attributes`` output. Pure."""
	operation = attrs.get("gen_ai.operation.name")
	out = {"langfuse.observation.type": LANGFUSE_TYPE_BY_OPERATION.get(operation, "span")}
	session = attrs.get("huf.flow_run") or attrs.get("huf.agent_run")
	if session:
		out["langfuse.session.id"] = str(session)
	return out


# --- mapping ---------------------------------------------------------------------------------


def _ts(value) -> int | None:
	if not value:
		return None
	if isinstance(value, str):
		value = frappe.utils.get_datetime(value)
	if isinstance(value, datetime):
		return int(value.timestamp() * 1_000_000_000)
	return None


def _scalar(value):
	if isinstance(value, (bool, int, float, str)):
		return value
	return json.dumps(value, default=str)


def map_attributes(row: dict, capture_content: bool = False) -> dict:
	"""GenAI semconv + ``huf.*`` attributes for one stored span row. Pure, no frappe access."""
	raw = row.get("attrs") or {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError:
			raw = {}
	stored = redact_attrs(raw if isinstance(raw, dict) else {}, capture_content)
	kind = row.get("kind")
	out: dict = {"huf.span.kind": kind}
	operation = OPERATION_BY_KIND.get(kind)
	if operation:
		out["gen_ai.operation.name"] = operation

	model = stored.pop("model", None)
	if model:
		out["gen_ai.request.model"] = str(model)
		if "/" in str(model):
			out["gen_ai.system"] = str(model).split("/", 1)[0]
	for src, dst in (("input_tokens", "gen_ai.usage.input_tokens"), ("output_tokens", "gen_ai.usage.output_tokens")):
		if src in stored:
			out[dst] = stored.pop(src)
	if stored.get("finish_reason"):
		out["gen_ai.response.finish_reasons"] = [str(stored.pop("finish_reason"))]
	else:
		stored.pop("finish_reason", None)
	tool = stored.pop("tool_name", None) or stored.pop("tool", None)
	if tool:
		out["gen_ai.tool.name"] = str(tool)
	for key in ("agent_run", "flow_run", "flow_node_id"):
		if row.get(key):
			out[f"huf.{key}"] = str(row[key])
	if row.get("error_code"):
		out["error.type"] = str(row["error_code"])
	for key, value in stored.items():
		if value is not None:
			out[f"huf.attr.{key}"] = _scalar(value)
	return out


def span_name(row: dict) -> str:
	"""``{operation} {model}`` per GenAI convention, else the stored name."""
	op = OPERATION_BY_KIND.get(row.get("kind"))
	name = (row.get("span_name") or row.get("kind") or "span").strip()
	return f"{op} {name}" if op and not name.startswith(op) else name


def keep_for_export(row: dict, rate: float) -> bool:
	"""Errors/cancelled always; ok spans per rate, decided per trace so traces stay whole."""
	if row.get("status") != "ok" or rate >= 1:
		return True
	if rate <= 0:
		return False
	bucket = int(hashlib.sha256(str(row.get("trace_id")).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
	return bucket < rate


def _span_attributes(row: dict, capture_content: bool, langfuse: bool) -> dict:
	attrs = map_attributes(row, capture_content)
	if langfuse:
		attrs.update(langfuse_attributes(attrs))
	return attrs


def build_readable_span(row: dict, capture_content: bool = False, langfuse: bool = False):
	"""Convert a stored row into an SDK ``ReadableSpan`` carrying the stored trace/span ids."""
	try:
		from opentelemetry.sdk.resources import Resource
		from opentelemetry.sdk.trace import ReadableSpan
		from opentelemetry.trace import SpanContext, SpanKind, Status, StatusCode, TraceFlags
	except ImportError as exc:
		raise OTelUnavailable("opentelemetry-sdk is not installed") from exc

	def ctx(trace_id, span_id, remote=False):
		return SpanContext(int(trace_id, 16), int(span_id, 16), remote, TraceFlags(TraceFlags.SAMPLED))

	parent = ctx(row["trace_id"], row["parent_span_id"], True) if row.get("parent_span_id") else None
	start = _ts(row.get("started_at")) or time.time_ns()
	end = _ts(row.get("ended_at")) or start
	if row.get("status") == "ok":
		status = Status(StatusCode.OK)
	else:
		status = Status(StatusCode.ERROR, str(row.get("error_code") or row.get("status") or "")[:140] or None)
	return ReadableSpan(
		name=span_name(row),
		context=ctx(row["trace_id"], row["span_id"]),
		parent=parent,
		resource=Resource.create({"service.name": "huf"}),
		attributes=_span_attributes(row, capture_content, langfuse),
		kind=SpanKind.CLIENT if row.get("kind") == "llm_call" else SpanKind.INTERNAL,
		status=status,
		start_time=start,
		end_time=end,
	)


# --- job -------------------------------------------------------------------------------------


def _setting(fieldname, default=None):
	try:
		value = frappe.db.get_single_value("Agent Settings", fieldname)
		return default if value is None else value
	except Exception:  # noqa: BLE001
		return default


def _make_exporter(endpoint: str, headers: dict):
	try:
		from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
	except ImportError as exc:
		raise OTelUnavailable("opentelemetry-exporter-otlp-proto-http is not installed") from exc
	path = urlparse(endpoint).path
	url = endpoint if path.strip("/") else endpoint.rstrip("/") + "/v1/traces"
	return OTLPSpanExporter(endpoint=url, headers=headers, timeout=10)


def _log(title: str, message: str) -> None:
	try:
		frappe.log_error(title=title, message=message)
	except Exception:  # noqa: BLE001, S110
		pass


def _set_backoff(failures: int) -> None:
	delay = min(MAX_BACKOFF_SECONDS, 30 * (2 ** max(0, failures - 1)))
	frappe.cache().set_value(_BACKOFF_KEY, {"failures": failures, "until": time.time() + delay})


def lag_seconds() -> float | None:
	"""Age of the oldest unexported span (exporter lag metric); None when nothing is pending."""
	oldest = frappe.db.get_value(DOCTYPE, {"exported_at": ["is", "not set"]}, "started_at", order_by="started_at asc")
	if not oldest:
		return None
	return max(0.0, (frappe.utils.now_datetime() - frappe.utils.get_datetime(oldest)).total_seconds())


def enqueue_export() -> None:
	"""Scheduler entry point: cheap checks, then hand off to a worker. Never raises."""
	try:
		if not int(_setting("otel_enabled", 0) or 0) or not _setting("otel_endpoint"):
			return
		frappe.enqueue(
			"huf.ai.observability.otel_export.export_spans",
			queue="long",
			job_id="huf_otel_export_spans",
			deduplicate=True,
		)
	except Exception:  # noqa: BLE001
		_log("Huf OTLP enqueue failed", frappe.get_traceback())


def export_spans(batch_size: int = BATCH_SIZE, exporter=None) -> dict:
	"""Export one batch of unexported spans. Returns a status dict; never raises.

	``exporter`` (any object with ``export(spans)``) is injectable for tests.
	"""
	result = {"status": "disabled", "exported": 0, "skipped": 0}
	try:
		if not int(_setting("otel_enabled", 0) or 0):
			return result
		state = frappe.cache().get_value(_BACKOFF_KEY) or {}
		if state.get("until", 0) > time.time():
			return {**result, "status": "backoff"}
		endpoint = validate_endpoint(_setting("otel_endpoint", ""))
		capture = bool(int(_setting("otel_capture_content", 0) or 0))
		langfuse = is_langfuse_endpoint(endpoint)
		try:
			rate = float(_setting("otel_sample_rate", 1.0))
		except (TypeError, ValueError):
			rate = 1.0

		rows = frappe.get_all(
			DOCTYPE,
			filters={"exported_at": ["is", "not set"]},
			fields=["*"],
			order_by="started_at asc",
			limit=max(1, int(batch_size)),
		)
		if not rows:
			frappe.cache().delete_value(_BACKOFF_KEY)
			return {**result, "status": "idle"}

		keep = [r for r in rows if keep_for_export(r, rate)]
		skipped = len(rows) - len(keep)
		if keep:
			if exporter is None:
				from frappe.utils.password import get_decrypted_password

				headers = parse_headers(get_decrypted_password("Agent Settings", "Agent Settings", "otel_headers", raise_exception=False))
				exporter = _make_exporter(endpoint, headers)
			outcome = exporter.export([build_readable_span(r, capture, langfuse) for r in keep])
			if getattr(outcome, "name", str(outcome)) != "SUCCESS":
				raise RuntimeError("OTLP collector rejected the batch")

		now = frappe.utils.now_datetime()
		frappe.db.set_value(DOCTYPE, {"name": ["in", [r["name"] for r in rows]]}, "exported_at", now, update_modified=False)
		frappe.db.commit()  # noqa: FBT003 - background job: persist progress per batch
		frappe.cache().delete_value(_BACKOFF_KEY)
		lag = lag_seconds()
		frappe.cache().set_value(_LAG_KEY, lag)
		return {"status": "ok", "exported": len(keep), "skipped": skipped, "lag_seconds": lag}
	except EndpointRejected as exc:
		_log("Huf OTLP endpoint rejected", str(exc))
		return {**result, "status": "endpoint_rejected"}
	except OTelUnavailable as exc:
		_log("Huf OTLP unavailable", str(exc))
		return {**result, "status": "unavailable"}
	except Exception as exc:  # noqa: BLE001 - collector failure must never affect runs
		try:
			failures = int((frappe.cache().get_value(_BACKOFF_KEY) or {}).get("failures", 0)) + 1
			_set_backoff(failures)
		except Exception:  # noqa: BLE001, S110
			pass
		_log("Huf OTLP export failed", f"{type(exc).__name__}: {exc}")
		return {**result, "status": "error"}
