"""Central RQ queue router for Huf jobs (T01-PR1).

``resolve_queue(kind)`` decides the queue and timeout floor for every
agent/run related job. The default map reproduces the historical hard-coded
queues exactly; operators opt in per site with ``huf_queue_map`` in site
config, e.g. ``{"agent_run_interactive": "huf-interactive"}`` or
``{"code_execution": {"queue": "huf-code", "timeout": 900}}``.

Kind ``knowledge`` covers knowledge ingestion, bulk imports, indexing and memory
projection; ``ocr`` covers File-upload text extraction. Each call site passes its
own ``legacy_queue`` (``long`` for bulk jobs, ``default`` otherwise), so an unset
map changes nothing; a mapped queue replaces the legacy queue for every site of
that kind.

Site conf:
- ``huf_queue_map``: JSON/dict kind -> queue name or {queue, timeout}.
- ``huf_queue_strict``: 1 -> enqueue to a worker-less non-legacy queue throws;
  0 (default) -> log and fall back to the legacy queue. Never silently dropped.
"""

from __future__ import annotations

import json
import re

import frappe

KIND_AGENT_RUN_INTERACTIVE = "agent_run_interactive"
KIND_AGENT_RUN_BACKGROUND = "agent_run_background"
KIND_CODE_EXECUTION = "code_execution"
KIND_FLOW_STEP = "flow_step"
KIND_KNOWLEDGE = "knowledge"
KIND_OCR = "ocr"
KIND_AUTOMATION = "automation"
KIND_HOUSEKEEPING = "housekeeping"

# kind -> legacy queue (today's behaviour exactly)
DEFAULT_QUEUE_MAP: dict[str, str] = {
	KIND_AGENT_RUN_INTERACTIVE: "default",
	KIND_AGENT_RUN_BACKGROUND: "default",
	KIND_CODE_EXECUTION: "code-execution",
	KIND_FLOW_STEP: "default",
	KIND_KNOWLEDGE: "default",
	KIND_OCR: "default",
	KIND_AUTOMATION: "long",
	KIND_HOUSEKEEPING: "default",
}

# Job kinds a Runtime Pool may re-route.
POOL_KINDS = frozenset({KIND_AGENT_RUN_INTERACTIVE, KIND_AGENT_RUN_BACKGROUND})

QUEUE_NAME_RE = re.compile(r"^[a-z0-9-]{1,40}$")


def valid_queue_name(name) -> bool:
	return isinstance(name, str) and bool(QUEUE_NAME_RE.match(name))


def _load_conf_map() -> dict:
	raw = frappe.conf.get("huf_queue_map") if getattr(frappe, "conf", None) else None
	if not raw:
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError:
			return {}
	return raw if isinstance(raw, dict) else {}


def resolve_queue(kind: str, agent=None, profile=None, legacy_queue: str | None = None, pool=None) -> tuple[str, int | None]:
	"""Return ``(queue, timeout_floor)`` for a job kind.

	Invalid kinds/names fall back to the legacy queue. ``legacy_queue``
	overrides the default-map entry for call sites with a dynamic legacy
	queue (e.g. flow code uses ``huf_flow_code_queue``).
	"""
	legacy = legacy_queue or DEFAULT_QUEUE_MAP.get(kind, "default")
	if pool is not None and kind in POOL_KINDS:
		# A pool wins only when set (T01-PR3). Invalid names fall back below.
		if valid_queue_name(pool.queue):
			return pool.queue, None
		frappe.log_error(f"Invalid pool queue {pool.queue!r} for pool {pool.name}; ignoring pool", "Huf Queue Router")
	entry = _load_conf_map().get(kind)
	timeout = None
	if isinstance(entry, dict):
		timeout = entry.get("timeout")
		entry = entry.get("queue")
	if entry is None:
		return legacy, None
	if not valid_queue_name(entry):
		frappe.log_error(f"Invalid queue name {entry!r} for kind {kind!r}; using {legacy}", "Huf Queue Router")
		return legacy, None
	try:
		timeout = int(timeout) if timeout else None
	except (TypeError, ValueError):
		timeout = None
	return entry, timeout


def _queue_has_workers(queue: str) -> bool:
	"""True when frappe accepts the queue and at least one worker listens."""
	from huf.ai.runtime.doctor import is_registered, worker_count

	return is_registered(queue) and worker_count(queue) > 0


def enqueue_job(kind: str, method, *, legacy_queue: str | None = None, pool=None, **kw):
	"""Drop-in for ``frappe.enqueue`` that routes by job kind."""
	legacy = legacy_queue or DEFAULT_QUEUE_MAP.get(kind, "default")
	queue, floor = resolve_queue(kind, legacy_queue=legacy, pool=pool)
	if queue != legacy:
		try:
			has_workers = _queue_has_workers(queue)
		except Exception:
			has_workers = True  # cannot tell: do not block
		if not has_workers:
			if frappe.conf.get("huf_queue_strict"):
				frappe.throw(f"No worker is listening on queue {queue!r} (huf_queue_strict=1)")
			frappe.log_error(
				f"No worker on queue {queue!r} for {kind}; falling back to {legacy!r}", "Huf Queue Router"
			)
			queue, floor = legacy, None
	if floor is not None:
		cur = kw.get("timeout")
		kw["timeout"] = max(int(cur), floor) if cur else floor
	return frappe.enqueue(method, queue=queue, **kw)
