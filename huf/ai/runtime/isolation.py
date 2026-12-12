"""Isolation tiers for Execution Profiles (T01-PR2).

The core (``Tier``, ``required_tier``, ``satisfies``, ``max_tier_for_provider``)
is frappe-free. ``assert_tier`` is the single enforcement entry point used by
the python / ssh / docker tools; it imports frappe lazily.

Tier privilege order (most to least privileged): Trusted > Restricted > Untrusted.
A profile satisfies a tool when its tier is at least as privileged as the tool
requires. Matrix:

    tool kind       required tier   notes
    python          Restricted      same-host RestrictedPython is classed Restricted
    ssh             Trusted         remote shell
    docker_cli      Trusted         admin-level host control
    sandbox_container Untrusted     hardened container provider (PR10)

Provider ceilings (the least restrictive tier a profile may *claim*):
    local_python -> Restricted (cannot be Untrusted), ssh/docker_* -> Trusted,
    desktop -> Trusted.  Provider ``sandbox_container`` may be Untrusted.

Enforcement is warn-only unless site conf ``huf_enforce_isolation_tier`` is 1.
"""

from __future__ import annotations

import enum
import json
from typing import Any


class Tier(str, enum.Enum):
	TRUSTED = "Trusted"
	RESTRICTED = "Restricted"
	UNTRUSTED = "Untrusted"


# Higher = more privileged.
_PRIVILEGE = {Tier.UNTRUSTED: 0, Tier.RESTRICTED: 1, Tier.TRUSTED: 2}

TIER_VALUES = tuple(t.value for t in Tier)
DEFAULT_TIER = Tier.RESTRICTED

PROVIDERS = ("local_python", "ssh", "docker_local", "docker_remote", "e2b", "microvm", "desktop")
IMPLEMENTED_PROVIDERS = ("local_python", "ssh", "docker_local", "docker_remote", "e2b", "microvm")
# Providers that only ever run hostile-code profiles.
UNTRUSTED_ONLY_PROVIDERS = ("microvm",)
DEFAULT_PROVIDER = "local_python"

KIND_PYTHON = "python"
KIND_SSH = "ssh"
KIND_DOCKER_CLI = "docker_cli"
KIND_SANDBOX_CONTAINER = "sandbox_container"

_REQUIRED = {
	KIND_PYTHON: Tier.RESTRICTED,
	KIND_SSH: Tier.TRUSTED,
	KIND_DOCKER_CLI: Tier.TRUSTED,
	KIND_SANDBOX_CONTAINER: Tier.UNTRUSTED,
}

_PROVIDER_CEILING = {
	"local_python": Tier.RESTRICTED,
	"ssh": Tier.TRUSTED,
	"docker_local": Tier.TRUSTED,
	"docker_remote": Tier.TRUSTED,
	"e2b": Tier.TRUSTED,
	"microvm": Tier.TRUSTED,
	"desktop": Tier.TRUSTED,
}


class IsolationTierError(PermissionError):
	"""Raised when a profile's tier is below what a tool requires (enforce mode)."""


def coerce_tier(value: Any, default: Tier = DEFAULT_TIER) -> Tier:
	"""Parse a tier string; unknown/empty values fall back to ``default``."""
	if isinstance(value, Tier):
		return value
	text = str(value or "").strip().lower()
	for tier in Tier:
		if tier.value.lower() == text:
			return tier
	return default


def required_tier(tool_kind: str) -> Tier:
	"""Tier a tool kind requires. Unknown kinds fail closed to Trusted."""
	return _REQUIRED.get(tool_kind, Tier.TRUSTED)


def satisfies(profile_tier: Any, required: Any) -> bool:
	return _PRIVILEGE[coerce_tier(profile_tier)] >= _PRIVILEGE[coerce_tier(required, Tier.TRUSTED)]


def max_tier_for_provider(provider: str | None) -> Tier:
	"""Most privileged tier a profile on ``provider`` may claim... (see module docs)."""
	return _PROVIDER_CEILING.get(provider or DEFAULT_PROVIDER, Tier.RESTRICTED)


def tier_allowed_for_provider(tier: Any, provider: str | None) -> bool:
	"""``local_python`` may not be Untrusted; ``microvm`` may only be Untrusted."""
	t = coerce_tier(tier)
	if (provider or DEFAULT_PROVIDER) in UNTRUSTED_ONLY_PROVIDERS:
		return t is Tier.UNTRUSTED
	if t is Tier.UNTRUSTED and (provider or DEFAULT_PROVIDER) in ("local_python", "ssh", "desktop"):
		return False
	return True


def parse_json_list(value: Any) -> list:
	if not value:
		return []
	if isinstance(value, list):
		return value
	try:
		parsed = json.loads(value)
	except (TypeError, ValueError):
		return []
	return parsed if isinstance(parsed, list) else []


def profile_tier(profile: Any) -> Tier:
	"""Tier of a profile-like object; no profile / legacy blank = Restricted."""
	if profile is None:
		return DEFAULT_TIER
	return coerce_tier(getattr(profile, "isolation_tier", None))


def enforcement_enabled() -> bool:
	import frappe

	try:
		return bool(int(frappe.conf.get("huf_enforce_isolation_tier") or 0))
	except (TypeError, ValueError):
		return False


def wrapper_strict() -> bool:
	"""``huf_docker_wrapper_strict`` (T01-PR11): default ON everywhere; only an explicit 0 relaxes."""
	import frappe

	try:
		value = frappe.conf.get("huf_docker_wrapper_strict")
	except Exception:  # noqa: BLE001
		return True
	if value is None or value == "":
		return True
	try:
		return bool(int(value))
	except (TypeError, ValueError):
		return True


def assert_tier(profile: Any, tool_kind: str, *, enforce: bool | None = None, context: dict | None = None) -> dict:
	"""Single enforcement point. Returns ``{allowed, enforced, tier, required, message}``.

	Mismatch in warn mode: logs and writes an Error Log audit entry, returns
	``allowed=True``. In enforce mode raises ``IsolationTierError``.
	"""
	if enforce is None:
		enforce = enforcement_enabled()
	tier = profile_tier(profile)
	required = required_tier(tool_kind)
	result = {
		"allowed": True,
		"enforced": bool(enforce),
		"tier": tier.value,
		"required": required.value,
		"tool_kind": tool_kind,
		"message": None,
	}
	if satisfies(tier, required):
		return result
	name = getattr(profile, "profile_name", None) or getattr(profile, "name", None) or "<none>"
	message = (
		f"Execution profile '{name}' has isolation tier {tier.value}; "
		f"{tool_kind} requires {required.value}."
	)
	result["message"] = message
	_audit(message, tool_kind, name, tier, required, enforce, context)
	if enforce:
		result["allowed"] = False
		raise IsolationTierError(message)
	return result


# Always blocked, even with huf_docker_wrapper_strict=0.
HARD_BLOCK_MARKERS = (
	"--privileged is not allowed",
	"mounting the docker socket is not allowed",
	"mounting the host root is not allowed",
	"compose config is not renderable",
)

_DANGEROUS_CAPS = {
	"all", "sys_admin", "sys_module", "sys_ptrace", "sys_rawio", "sys_boot", "sys_time",
	"dac_read_search", "net_admin", "mac_admin", "bpf", "syslog",
}
_SENSITIVE_HOST_DIRS = ("/etc", "/proc", "/sys", "/root", "/boot", "/dev", "/var/lib/docker", "/run", "/var/run")
# docker run -v/--mount sources: also home dirs (bench, ~/.ssh), system trees and service data.
_RUN_DENIED_HOST_DIRS = _SENSITIVE_HOST_DIRS + (
	"/home", "/opt", "/srv", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/var/lib", "/var/log",
)
_SHARED_NAMESPACE_FLAGS = ("--pid", "--network", "--net", "--ipc", "--uts")


def _cap_values(norm: list[str], i: int) -> str | None:
	low = norm[i].lower()
	if low.startswith("--cap-add="):
		return low.split("=", 1)[1]
	if low == "--cap-add" and i + 1 < len(norm):
		return norm[i + 1].lower()
	return None


def _normalize_host_path(path: str) -> str:
	"""Collapse //, /./, trailing slashes and .. so policy compares canonical paths."""
	import posixpath

	path = path.strip().strip("\"'")
	if not path.startswith("/"):
		return path
	return "/" + posixpath.normpath("/" + path.lstrip("/")).lstrip("/")


def _mount_sources(spec: str, is_mount: bool) -> list[tuple[str, str]]:
	"""Parse a -v/--volume or --mount value into [(source, target)] key/value style."""
	spec = spec.strip()
	if is_mount:
		kv: dict[str, str] = {}
		for part in spec.split(","):
			k, _, v = part.partition("=")
			kv[k.strip().lower()] = v.strip()
		src = kv.get("source", kv.get("src", ""))
		dst = kv.get("target", kv.get("destination", kv.get("dst", "")))
		if kv.get("type", "bind").lower() == "volume" and not src.startswith("/"):
			return []
		return [(src, dst)]
	parts = spec.split(":")
	return [(parts[0], parts[1] if len(parts) > 1 else "")]


def _sensitive_source(vol: str, is_mount: bool = False, dirs: tuple[str, ...] = _SENSITIVE_HOST_DIRS) -> bool:
	for src, _dst in _mount_sources(vol, is_mount):
		src = _normalize_host_path(src)
		if src.startswith("/") and any(src == d or src.startswith(d + "/") for d in dirs):
			return True
	return False


def _is_host_root(vol: str, is_mount: bool) -> bool:
	return any(_normalize_host_path(src) == "/" for src, _ in _mount_sources(vol, is_mount))


def _has_docker_sock(vol: str, is_mount: bool) -> bool:
	if "docker.sock" in vol.lower():
		return True
	return any(
		_normalize_host_path(x).endswith("/docker.sock")
		for x in [s for s, _ in _mount_sources(vol, is_mount)]
	)


_ROOT_USERS = {"", "0", "root", "0:0", "root:root", "0:root", "root:0"}


def reject_docker_args(args: list[str], tool_policy: bool = False) -> str | None:
	"""Return a reason if docker CLI args request host-level privilege, else None.

	Reasons in ``HARD_BLOCK_MARKERS`` are blocked regardless of ``huf_docker_wrapper_strict``.
	``tool_policy`` (the model-facing docker tool) also denies broad host trees as bind sources and ``--user root``.
	"""
	norm = [str(a) for a in args]
	for i, a in enumerate(norm):
		low = a.lower()
		nxt = norm[i + 1].lower() if i + 1 < len(norm) else ""
		if low in ("--privileged", "--privileged=true"):
			return "--privileged is not allowed"
		for flag in ("--pid", "--network", "--net", "--ipc", "--uts", "--userns", "--cgroupns"):
			if low == f"{flag}=host" or (low == flag and nxt == "host"):
				return f"{flag}=host is not allowed"
		for flag in _SHARED_NAMESPACE_FLAGS:
			val = low.split("=", 1)[1] if low.startswith(f"{flag}=") else (nxt if low == flag else "")
			if val.startswith("container:"):
				return f"{flag}=container: (sharing another container's namespace) is not allowed"
		if low == "--volumes-from" or low.startswith("--volumes-from="):
			return "--volumes-from is not allowed"
		if tool_policy and (low == "--user" or low.startswith("--user=")):
			val = low.split("=", 1)[1] if low.startswith("--user=") else nxt
			if val.strip() in _ROOT_USERS:
				return "running as root (--user) is not allowed"
		cap = _cap_values(norm, i)
		if cap is not None:
			cap = cap.removeprefix("cap_")
			if cap in _DANGEROUS_CAPS:
				return f"--cap-add={cap.upper()} is not allowed"
		if low == "--security-opt" or low.startswith("--security-opt="):
			opt = low.split("=", 1)[1] if low.startswith("--security-opt=") else nxt
			if "unconfined" in opt or opt.replace(" ", "") in ("no-new-privileges=false",):
				return "weakening --security-opt is not allowed"
		if low == "--device" or low.startswith("--device=") or low.startswith("--device-cgroup-rule"):
			return "host device passthrough is not allowed"
		vol = None
		is_mount = False
		if low in ("-v", "--volume"):
			vol = norm[i + 1] if i + 1 < len(norm) else ""
		elif low.startswith("--volume="):
			vol = a.split("=", 1)[1]
		elif low.startswith("-v") and not low.startswith("--") and len(low) > 2:
			vol = a[2:]
		elif low == "--mount":
			vol, is_mount = (norm[i + 1] if i + 1 < len(norm) else ""), True
		elif low.startswith("--mount="):
			vol, is_mount = a.split("=", 1)[1], True
		if vol:
			if _has_docker_sock(vol, is_mount):
				return "mounting the docker socket is not allowed"
			if _is_host_root(vol, is_mount):
				return "mounting the host root is not allowed"
			if _sensitive_source(vol, is_mount, _RUN_DENIED_HOST_DIRS if tool_policy else _SENSITIVE_HOST_DIRS):
				return "mounting sensitive host directories is not allowed"
	return None


def reject_exec_args(args: list[str]) -> str | None:
	"""Policy for ``docker exec`` argv (everything before the container name)."""
	norm = [str(a) for a in args]
	for i, a in enumerate(norm):
		low = a.lower()
		if low in ("--privileged", "--privileged=true") or (
			low.startswith("-") and not low.startswith("--") and "privileged" in low
		):
			return "--privileged is not allowed"
		if low in ("-u", "--user") or low.startswith("--user="):
			val = low.split("=", 1)[1] if low.startswith("--user=") else (
				norm[i + 1].lower() if i + 1 < len(norm) else ""
			)
			if val.strip() in _ROOT_USERS:
				return "exec as root (--user) is not allowed"
	return None


def reject_compose_config(config: dict) -> str | None:
	"""Apply the docker-run policy to every service of a rendered compose config.

	``config`` is the output of ``docker compose config --format json``.
	"""
	if not isinstance(config, dict):
		return "compose config is not renderable"
	services = config.get("services")
	if not isinstance(services, dict):
		return "compose config has no services"
	for section in ("secrets", "configs"):
		for key, item in (config.get(section) or {}).items():
			src = item.get("file") if isinstance(item, dict) else None
			if src and (_has_docker_sock(src, False) or _is_host_root(src, False) or _sensitive_source(src)):
				return f"{section[:-1]} {key}: sensitive host file source is not allowed"
	for name, svc in services.items():
		if not isinstance(svc, dict):
			return f"service {name}: malformed definition"
		pref = f"service {name}: "
		if svc.get("privileged"):
			return pref + "--privileged is not allowed"
		for key in ("pid", "ipc", "uts", "userns_mode", "cgroup"):
			if str(svc.get(key, "")).lower() == "host":
				return pref + f"{key}=host is not allowed"
		if str(svc.get("network_mode", "")).lower() == "host":
			return pref + "--network=host is not allowed"
		if svc.get("devices") or svc.get("device_cgroup_rules"):
			return pref + "host device passthrough is not allowed"
		for cap in svc.get("cap_add") or []:
			if str(cap).lower().removeprefix("cap_") in _DANGEROUS_CAPS:
				return pref + f"--cap-add={str(cap).upper()} is not allowed"
		for opt in svc.get("security_opt") or []:
			if "unconfined" in str(opt).lower():
				return pref + "weakening --security-opt is not allowed"
		for vol in svc.get("volumes") or []:
			if isinstance(vol, str):
				spec, is_mount = vol, False
			elif isinstance(vol, dict):
				if str(vol.get("type", "bind")).lower() != "bind":
					continue
				spec, is_mount = f"type=bind,source={vol.get('source', '')},target={vol.get('target', '')}", True
			else:
				return pref + "malformed volume"
			if _has_docker_sock(spec, is_mount):
				return pref + "mounting the docker socket is not allowed"
			if _is_host_root(spec, is_mount):
				return pref + "mounting the host root is not allowed"
			if _sensitive_source(spec, is_mount):
				return pref + "mounting sensitive host directories is not allowed"
	return None


def is_hard_block(reason: str | None) -> bool:
	return bool(reason) and reason in HARD_BLOCK_MARKERS


def _audit(message, tool_kind, name, tier, required, enforce, context):
	import frappe

	try:
		frappe.logger("huf").warning(f"[isolation-tier] {'REJECT' if enforce else 'WARN'} {message}")
		frappe.log_error(
			title=f"Huf isolation tier {'rejected' if enforce else 'mismatch (warn-only)'}"[:140],
			message=json.dumps(
				{
					"message": message,
					"tool_kind": tool_kind,
					"profile": name,
					"tier": tier.value,
					"required": required.value,
					"enforced": bool(enforce),
					"user": getattr(getattr(frappe, "session", None), "user", None),
					"context": context or {},
				},
				default=str,
			),
		)
	except Exception:
		pass
