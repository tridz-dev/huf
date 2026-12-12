"""Unified Executor registry (T01-PR12).

One read model over every place work can run: ``Executor`` rows (local worker, remote headless
runner, docker, gpu, external agent) plus Desktop executors, which are *projected* from their
Redis leases (``ai/desktop/executor.py``) without moving their storage or changing their
protocol. Nothing here changes the run path; dispatch and tools may consult it for capability
discovery.

Visibility is enforced server-side: an ``owner_scope=user`` Executor is visible and usable only
by its ``owner_user`` (System Managers excepted); ``executor.manage`` lets a user manage their
own user-scoped entries only.
"""

from __future__ import annotations

import json

import frappe
from frappe import _

from huf.ai.runtime.core.ops import (
	HEADLESS_DEFERRED_OPS,
	HEADLESS_EXTRA_OP_CAPABILITY,
	HEADLESS_IMPLEMENTED_OPS,
	OP_CAPABILITY,
)

KINDS = ("local_worker", "remote_headless", "docker", "gpu", "desktop", "external_agent")
OWNER_SCOPES = ("user", "pool", "site")
WRITE_PTYPES = ("write", "create", "delete", "save", "submit", "cancel", "amend")
CAPABILITY = "executor.manage"


# --------------------------------------------------------------------------
# Permissions
# --------------------------------------------------------------------------


def _is_admin(user: str) -> bool:
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def _can_manage(user: str) -> bool:
	from huf.permissions import has_capability

	return has_capability(user, CAPABILITY)


def has_doc_permission(doc, user: str, ptype: str | None = None) -> bool:
	if _is_admin(user):
		return True
	scope = doc.get("owner_scope") or "site"
	owner = doc.get("owner_user")
	if scope == "user":
		if not owner or owner != user:
			return False
		return _can_manage(user) if ptype in WRITE_PTYPES else True
	if ptype in WRITE_PTYPES:
		return False  # site/pool entries are admin-managed
	if scope == "site":
		return True
	return _can_manage(user)  # pool scope


def permission_query_conditions(user: str) -> str:
	if _is_admin(user):
		return ""
	esc = frappe.db.escape(user)
	clauses = [
		"`tabExecutor`.`owner_scope`='site'",
		f"(`tabExecutor`.`owner_scope`='user' and `tabExecutor`.`owner_user`={esc})",
	]
	if _can_manage(user):
		clauses.append("`tabExecutor`.`owner_scope`='pool'")
	return "(" + " or ".join(clauses) + ")"


def _loads_strict(raw):
	try:
		return json.loads(raw)
	except ValueError:
		return None


def validate_executor(doc) -> None:
	if doc.kind not in KINDS:
		frappe.throw(_("Invalid executor kind."), frappe.ValidationError)
	if doc.owner_scope not in OWNER_SCOPES:
		frappe.throw(_("Invalid owner scope."), frappe.ValidationError)
	user = frappe.session.user
	if doc.owner_scope == "user":
		if not doc.owner_user:
			frappe.throw(_("Owner User is required for user-scoped executors."), frappe.ValidationError)
		if not _is_admin(user) and doc.owner_user != user:
			frappe.throw(_("You can only manage your own executors."), frappe.PermissionError)
	else:
		doc.owner_user = None
		if not _is_admin(user):
			frappe.throw(_("Only administrators manage pool and site executors."), frappe.PermissionError)
	if doc.owner_scope == "pool" and not doc.pool:
		frappe.throw(_("Runtime Pool is required for pool-scoped executors."), frappe.ValidationError)
	if doc.kind == "desktop":
		frappe.throw(
			_("Desktop executors are projected from their live lease and cannot be created manually."),
			frappe.ValidationError,
		)
	if doc.runner and doc.pool and frappe.db.get_value("Runner", doc.runner, "pool") != doc.pool:
		frappe.throw(_("Runner belongs to a different pool."), frappe.ValidationError)
	if doc.capabilities and not isinstance(doc.capabilities, str):
		doc.capabilities = json.dumps(doc.capabilities)
	if doc.capabilities and not isinstance(_loads_strict(doc.capabilities), dict):
		frappe.throw(_("Capabilities must be a JSON object."), frappe.ValidationError)
	if doc.disabled:
		doc.status = "Disabled"
	elif doc.status == "Disabled":
		doc.status = "Unknown"


# --------------------------------------------------------------------------
# Read model
# --------------------------------------------------------------------------


def op_scope() -> dict:
	"""Headless op table: each op is listed as implemented or deferred."""
	table = {}
	for op in sorted(HEADLESS_IMPLEMENTED_OPS):
		table[op] = {
			"status": "implemented",
			"capability": OP_CAPABILITY.get(op) or HEADLESS_EXTRA_OP_CAPABILITY.get(op),
		}
	for op in sorted(HEADLESS_DEFERRED_OPS):
		table[op] = {"status": "deferred", "capability": OP_CAPABILITY.get(op)}
	return table


def _loads(raw) -> dict:
	if isinstance(raw, dict):
		return raw
	try:
		v = json.loads(raw) if raw else {}
	except ValueError:
		return {}
	return v if isinstance(v, dict) else {}


def _row_from_doc(row: dict) -> dict:
	caps = _loads(row.get("capabilities"))
	status = row.get("status") or "Unknown"
	if row.get("runner"):
		rd = frappe.db.get_value(
			"Runner", row["runner"], ["status", "capabilities", "last_seen", "disabled"], as_dict=True
		)
		if rd:
			caps = {**_loads(rd.capabilities), **caps}
			status = "Disabled" if rd.disabled else rd.status
			row["last_seen"] = rd.last_seen or row.get("last_seen")
	if row.get("disabled"):
		status = "Disabled"
	return {
		"id": row["name"],
		"source": "executor",
		"kind": row["kind"],
		"owner_scope": row["owner_scope"],
		"owner_user": row.get("owner_user"),
		"pool": row.get("pool"),
		"runner": row.get("runner"),
		"ssh_connection": row.get("ssh_connection"),
		"status": status,
		"last_seen": row.get("last_seen"),
		"capabilities": caps,
	}


def project_desktop(user: str) -> list[dict]:
	"""Desktop leases of ``user`` as registry rows. Read-only projection; storage unchanged."""
	from huf.ai.desktop import executor as desk

	out: list[dict] = []
	try:
		members = desk._raw_client().smembers(desk._k(desk._user_key(user))) or []
	except Exception:  # noqa: BLE001 - cache down: no projection
		return out
	for m in members:
		eid = m.decode() if isinstance(m, bytes) else m
		lease = desk._get_lease(eid)
		if not lease or lease.get("user") not in (None, user):
			continue
		ws = lease.get("workspace") or {}
		out.append(
			{
				"id": eid,
				"source": "desktop_lease",
				"kind": "desktop",
				"owner_scope": "user",
				"owner_user": user,
				"status": "Online" if desk.is_lease_live(eid) else "Offline",
				"workspace_label": ws.get("label"),
				"capabilities": {"capabilities": sorted(desk.lease_capabilities(eid))},
			}
		)
	return sorted(out, key=lambda r: r["id"])


def list_executors(user: str | None = None, kind: str | None = None) -> list[dict]:
	"""Executors visible to ``user`` (default: the session user), Desktop leases included."""
	user = user or frappe.session.user
	filters = {"kind": kind} if kind and kind != "desktop" else {}
	rows: list[dict] = []
	if kind != "desktop":
		for r in frappe.get_all(
			"Executor",
			filters=filters,
			fields=["*"],
			order_by="executor_name asc",
			limit_page_length=500,
		):
			if has_doc_permission(frappe._dict(r), user, "read"):
				rows.append(_row_from_doc(r))
	if kind in (None, "desktop") and user not in ("Guest",):
		rows.extend(project_desktop(user))
	return rows


def describe(executor_id: str, user: str | None = None) -> dict:
	"""Capabilities and op scope of one executor; PermissionError if not visible to ``user``."""
	user = user or frappe.session.user
	for row in list_executors(user):
		if row["id"] == executor_id:
			caps = row["capabilities"]
			ops = caps.get("ops") if isinstance(caps.get("ops"), list) else None
			if row["kind"] == "desktop":
				ops = sorted(
					op for op, cap in OP_CAPABILITY.items() if cap in set(caps.get("capabilities") or [])
				)
			return {**row, "ops": ops, "op_scope": op_scope() if caps.get("executor") == "headless" else None}
	if frappe.db.exists("Executor", executor_id):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	frappe.throw(_("Executor not found"), frappe.DoesNotExistError)


def resolve(executor_id: str, user: str | None = None, op: str | None = None) -> dict:
	"""Return the executor if ``user`` may use it (and it offers ``op``); raise otherwise."""
	info = describe(executor_id, user)
	if info["status"] in ("Disabled", "Offline"):
		frappe.throw(_("Executor {0} is {1}").format(executor_id, info["status"]), frappe.ValidationError)
	if op and info.get("ops") is not None and op not in info["ops"]:
		frappe.throw(_("Executor {0} does not offer {1}").format(executor_id, op), frappe.ValidationError)
	return info


def _require_executor_access() -> None:
	"""Signed-in users only; per-executor read permission is enforced row by row in list_executors."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def list_my_executors(kind: str | None = None) -> list[dict]:
	_require_executor_access()
	return list_executors(frappe.session.user, kind)


@frappe.whitelist()
def describe_executor(executor_id: str) -> dict:
	_require_executor_access()
	return describe(executor_id, frappe.session.user)
