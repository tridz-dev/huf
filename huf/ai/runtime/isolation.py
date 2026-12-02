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

PROVIDERS = ("local_python", "ssh", "docker_local", "docker_remote", "e2b", "desktop")
IMPLEMENTED_PROVIDERS = ("local_python", "ssh", "docker_local", "docker_remote", "e2b")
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
	"""``local_python`` may not be Untrusted: Untrusted needs a hardened provider."""
	t = coerce_tier(tier)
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
)

_DANGEROUS_CAPS = {
	"all", "sys_admin", "sys_module", "sys_ptrace", "sys_rawio", "sys_boot", "sys_time",
	"dac_read_search", "net_admin", "mac_admin", "bpf", "syslog",
}
_SENSITIVE_HOST_DIRS = ("/etc", "/proc", "/sys", "/root", "/boot", "/dev", "/var/lib/docker", "/run", "/var/run")


def _cap_values(norm: list[str], i: int) -> str | None:
	low = norm[i].lower()
	if low.startswith("--cap-add="):
		return low.split("=", 1)[1]
	if low == "--cap-add" and i + 1 < len(norm):
		return norm[i + 1].lower()
	return None


def _sensitive_source(vol: str) -> bool:
	src = vol.split(":", 1)[0]
	if "source=" in vol or "src=" in vol:
		m = [p.split("=", 1)[1] for p in vol.split(",") if p.startswith(("source=", "src="))]
		src = m[0] if m else src
	if not src.startswith("/"):
		return False
	src = "/" + src.strip("/")
	return any(src == d or src.startswith(d + "/") for d in _SENSITIVE_HOST_DIRS)


def reject_docker_args(args: list[str]) -> str | None:
	"""Return a reason if docker CLI args request host-level privilege, else None.

	Reasons in ``HARD_BLOCK_MARKERS`` are blocked regardless of ``huf_docker_wrapper_strict``.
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
		if low in ("-v", "--volume"):
			vol = nxt
		elif low.startswith("--volume="):
			vol = low.split("=", 1)[1]
		elif low.startswith("--mount"):
			vol = (low.split("=", 1)[1] if "=" in low else nxt)
		if vol:
			if "docker.sock" in vol:
				return "mounting the docker socket is not allowed"
			if vol.startswith("/:") or vol == "/" or "source=/," in vol or "src=/," in vol or vol.endswith("source=/"):
				return "mounting the host root is not allowed"
			if _sensitive_source(vol):
				return "mounting sensitive host directories is not allowed"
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
