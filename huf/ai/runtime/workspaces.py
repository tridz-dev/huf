"""Persistent workspaces and bindings (T01-PR13).

A ``Huf Workspace`` is a named, persistent storage area (site files directory,
named Docker volume or desktop-side dir) that a ``Workspace Binding`` attaches
to an Agent, Agent Conversation or Huf Project. This module owns the policy:

* every binding create AND every mount re-checks ``frappe.has_permission`` on
  the bound document for the acting user (tenant isolation);
* ``rw`` mounts take an advisory per-workspace lock (Redis ``SET NX EX``);
* conversations with no binding keep the legacy per-conversation directory
  (lazily wrapped as an implicit ``site_files`` workspace, no data move).

The doctype is named ``Huf Workspace`` because Frappe core already owns
``Workspace`` (desk workspaces).
"""

from __future__ import annotations

import os
import re
import uuid
from contextlib import contextmanager

import frappe
from frappe import _

WORKSPACE_DOCTYPE = "Huf Workspace"
BINDING_DOCTYPE = "Workspace Binding"
BACKINGS = ("site_files", "docker_volume", "desktop")
BINDABLE = ("Agent", "Agent Conversation", "Huf Project")
CAPABILITY = "workspace.manage"
SITE_SUBDIR = "huf_workspaces"
VOLUME_PREFIX = "huf-ws-"
LOCK_TTL_S = 900
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")


class WorkspaceError(frappe.ValidationError):
	pass


class WorkspaceLocked(WorkspaceError):
	pass


# ---------------------------------------------------------------- identity


def _safe_id(workspace_id: str) -> str:
	if not isinstance(workspace_id, str) or not _ID_RE.fullmatch(workspace_id):
		raise WorkspaceError("Invalid workspace id.")
	return workspace_id


def volume_name(workspace_id: str) -> str:
	return f"{VOLUME_PREFIX}{_safe_id(workspace_id).lower()}"


def site_files_path(workspace_id: str, create: bool = True) -> str:
	"""``<site>/private/huf_workspaces/<id>``; never escapes the base dir."""
	from frappe.utils import get_files_path

	base = os.path.realpath(os.path.join(get_files_path(is_private=True), SITE_SUBDIR))
	path = os.path.realpath(os.path.join(base, _safe_id(workspace_id)))
	if os.path.dirname(path) != base:
		raise WorkspaceError("Workspace path escapes the workspace root.")
	if create:
		os.makedirs(path, exist_ok=True)
	return path


# ------------------------------------------------------------- permissions


def is_admin(user: str) -> bool:
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def has_manage(user: str | None = None) -> bool:
	from huf.permissions import has_capability

	return has_capability(user or frappe.session.user, CAPABILITY)


def check_bound_permission(bound_doctype: str, bound_name: str, mode: str, user: str | None = None) -> None:
	"""Raise PermissionError unless ``user`` may use the bound doc (write for rw, read for ro)."""
	user = user or frappe.session.user
	if bound_doctype not in BINDABLE:
		raise WorkspaceError(_("Unsupported binding target: {0}").format(bound_doctype))
	if not frappe.db.exists(bound_doctype, bound_name):
		raise WorkspaceError(_("{0} {1} does not exist").format(bound_doctype, bound_name))
	ptype = "write" if mode == "rw" else "read"
	if not frappe.has_permission(bound_doctype, ptype, doc=bound_name, user=user):
		raise frappe.PermissionError(
			_("No {0} permission on {1} {2}").format(ptype, bound_doctype, bound_name)
		)


def _owner_ok(ws_owner: str | None, user: str) -> bool:
	return is_admin(user) or ws_owner == user or has_manage(user)


# ---------------------------------------------------------------- locking


def _lock_key(workspace_id: str) -> str:
	return frappe.cache.make_key(f"huf_workspace_lock:{_safe_id(workspace_id)}")


def acquire_lock(workspace_id: str, holder: str | None = None, ttl: int = LOCK_TTL_S) -> str:
	"""Take the rw advisory lock; returns the holder token. Raises WorkspaceLocked if held."""
	holder = holder or uuid.uuid4().hex
	if not frappe.cache.set(_lock_key(workspace_id), holder, nx=True, ex=int(ttl)):
		raise WorkspaceLocked(_("Workspace {0} is locked by another run.").format(workspace_id))
	return holder


def release_lock(workspace_id: str, holder: str) -> bool:
	key = _lock_key(workspace_id)
	current = frappe.cache.get(key)
	if isinstance(current, bytes):
		current = current.decode()
	if current != holder:
		return False
	frappe.cache.delete(key)
	return True


@contextmanager
def workspace_lock(workspace_id: str, holder: str | None = None):
	token = acquire_lock(workspace_id, holder)
	try:
		yield token
	finally:
		release_lock(workspace_id, token)


# ----------------------------------------------------------------- resolve


def _binding_candidates(conversation: str) -> list[tuple[str, str]]:
	cands = [("Agent Conversation", conversation)]
	row = frappe.db.get_value("Agent Conversation", conversation, ["agent", "project"], as_dict=True)
	if row:
		if row.get("project"):
			cands.append(("Huf Project", row.project))
		if row.get("agent"):
			cands.append(("Agent", row.agent))
	return cands


def find_binding(conversation: str) -> dict | None:
	"""Most specific enabled binding (conversation > project > agent), else None."""
	if not conversation:
		return None
	for doctype, name in _binding_candidates(conversation):
		rows = frappe.get_all(
			BINDING_DOCTYPE,
			filters={"bound_doctype": doctype, "bound_name": name, "disabled": 0},
			fields=["name", "workspace", "mode", "bound_doctype", "bound_name", "executor"],
			order_by="creation asc",
			limit=1,
			ignore_permissions=True,
		)
		if rows:
			return rows[0]
	return None


def resolve_mount(conversation: str, user: str | None = None) -> dict | None:
	"""Resolve + authorize the workspace mount for a conversation.

	Returns ``None`` when no binding exists (caller keeps the legacy per-
	conversation dir). Otherwise returns a mount dict. Re-checks permissions on
	every call; raises PermissionError / WorkspaceError (callers fail closed).
	"""
	user = user or frappe.session.user
	binding = find_binding(conversation)
	if not binding:
		return None
	ws = frappe.db.get_value(
		WORKSPACE_DOCTYPE,
		binding["workspace"],
		["name", "backing", "owner_user", "size_cap_mb", "disabled", "base_image", "volume_name"],
		as_dict=True,
	)
	if not ws or ws.disabled:
		raise WorkspaceError(_("Workspace {0} is missing or disabled").format(binding["workspace"]))
	if not _owner_ok(ws.owner_user, user):
		raise frappe.PermissionError(_("Workspace {0} belongs to another user").format(ws.name))
	check_bound_permission(binding["bound_doctype"], binding["bound_name"], binding["mode"], user)
	mount = {
		"workspace": ws.name,
		"backing": ws.backing,
		"mode": binding["mode"],
		"size_cap_mb": int(ws.size_cap_mb or 0),
		"base_image": ws.base_image,
		"executor": binding.get("executor"),
		"binding": binding["name"],
	}
	if ws.backing == "site_files":
		mount["path"] = site_files_path(ws.name)
	elif ws.backing == "docker_volume":
		mount["volume"] = ws.volume_name or volume_name(ws.name)
	return mount


def legacy_descriptor(conversation: str) -> dict:
	"""Implicit ``site_files`` workspace descriptor for an unbound conversation (no data move)."""
	return {
		"workspace": None,
		"backing": "site_files",
		"mode": "rw",
		"implicit": True,
		"conversation": conversation,
	}


# --------------------------------------------------------------- lifecycle


def remove_workspace_storage(workspace_id: str, backing: str, volume: str | None = None) -> None:
	"""Remove backing storage (called by the delete job). Docker removal is best effort."""
	if backing == "site_files":
		import shutil

		shutil.rmtree(site_files_path(workspace_id, create=False), ignore_errors=True)
	elif backing == "docker_volume":
		import subprocess

		try:
			subprocess.run(  # noqa: S603, S607 - volume name validated
				["docker", "volume", "rm", "-f", volume_name(workspace_id)],
				capture_output=True,
				timeout=30,
				check=False,
			)
		except Exception:  # noqa: BLE001
			frappe.log_error(title="Huf Workspace", message=f"volume removal failed for {workspace_id}")
