"""Container runtime policy for the Untrusted tier: gVisor (runsc) and Kata microVMs.

Frappe-free except for the audit helper, which imports frappe lazily and never
raises. The docker providers call these helpers; nothing here shells out.

Site config:
  ``huf_docker_untrusted_runtime``  runtime every Untrusted docker_local /
                                    docker_remote run must use (e.g. "runsc").
                                    Unset = Untrusted may use any allowed runtime.
                                    When set, an Untrusted run on a host without
                                    that runtime fails closed; it never falls back
                                    to plain runc.

Profile ``provider_config`` for docker_local / docker_remote (all optional):
  runtime   one of ``SANDBOX_RUNTIMES`` ("runc", "runsc")
  image     image reference (still checked against the image allowlist)
"""

from __future__ import annotations

import json
import os
import re

from huf.ai.runtime.providers.base import ProviderError

RUNC = "runc"
GVISOR = "runsc"
KATA_RUNTIMES = ("kata", "kata-qemu", "kata-clh", "kata-fc")
# Runtimes the plain docker providers may be asked for.
SANDBOX_RUNTIMES = (RUNC, GVISOR)
# Runtimes that add a second isolation boundary on top of the shared kernel.
HARDENED_RUNTIMES = (GVISOR, *KATA_RUNTIMES)
KVM_DEVICE = "/dev/kvm"

_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,127}(:[A-Za-z0-9._-]{1,128})?(@sha256:[a-f0-9]{64})?$")


def parse_docker_config(raw) -> dict:
	"""Validate ``provider_config`` for docker_local / docker_remote. Raises ``ProviderError``."""
	if not raw:
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as exc:
			raise ProviderError("provider_config must be valid JSON.") from exc
	if not isinstance(raw, dict):
		raise ProviderError("provider_config must be a JSON object.")
	unknown = set(raw) - {"runtime", "image"}
	if unknown:
		raise ProviderError(f"Unknown provider_config keys: {sorted(unknown)}")
	cfg = dict(raw)
	if "runtime" in cfg and cfg["runtime"] not in SANDBOX_RUNTIMES:
		raise ProviderError(f"provider_config.runtime must be one of {list(SANDBOX_RUNTIMES)}.")
	if "image" in cfg and not (isinstance(cfg["image"], str) and _IMAGE_RE.fullmatch(cfg["image"])):
		raise ProviderError("provider_config.image is not a valid image reference.")
	return cfg


def required_untrusted_runtime(value) -> str | None:
	"""Normalise ``huf_docker_untrusted_runtime``; unknown values fail closed (error)."""
	if value in (None, "", False):
		return None
	if value not in SANDBOX_RUNTIMES:
		raise ProviderError(f"huf_docker_untrusted_runtime must be one of {list(SANDBOX_RUNTIMES)}.")
	return value


def effective_runtime(tier, requested: str | None, required: str | None) -> str | None:
	"""Runtime a run must use. Untrusted + a site-required runtime: never weaker.

	Raises ``ProviderError`` when an Untrusted run asks for a runtime other than
	the required one (e.g. plain ``runc`` while ``runsc`` is required).
	"""
	if str(tier) != "Untrusted" or not required:
		return requested
	if requested and requested != required:
		raise ProviderError(
			f"Untrusted runs must use the {required!r} runtime; profile asked for {requested!r}."
		)
	return required


def probe(installed: list[str], kvm_present: bool | None = None) -> dict:
	"""Capability probe from the daemon's installed runtimes (no side effects)."""
	if kvm_present is None:
		kvm_present = os.path.exists(KVM_DEVICE)
	kata = [r for r in KATA_RUNTIMES if r in installed]
	return {
		"installed": sorted(installed),
		"gvisor": GVISOR in installed,
		"kata": kata,
		"kvm_device": bool(kvm_present),
		"microvm_ready": bool(kata) and bool(kvm_present),
	}


def audit(event: str, **context) -> None:
	"""Record a runtime-policy event in the log and the Error Log. Never raises."""
	try:
		import frappe

		frappe.logger("huf").warning(f"[sandbox-runtime] {event} {context}")
		frappe.log_error(
			title=f"Huf sandbox runtime: {event}"[:140],
			message=json.dumps(
				{"event": event, "user": getattr(getattr(frappe, "session", None), "user", None), **context},
				default=str,
			),
		)
	except Exception:  # noqa: BLE001, S110 - audit must not mask the real error
		pass


def refuse(event: str, message: str, **context):
	"""Audit then raise ``ProviderError(message)`` (fail closed, clear error)."""
	audit(event, message=message, **context)
	raise ProviderError(message)
