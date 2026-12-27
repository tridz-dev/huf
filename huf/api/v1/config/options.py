"""Request options for bundles, prune, saved plans and revisions (pure, no database access).

A *bundle* is a named set of resources applied together (for example `team/prod`). The ledger records which
bundle each resource belongs to, so a later request for the same bundle can prune what it no longer lists. A
request for another bundle may not adopt or change a resource that one bundle owns unless it sends `takeover`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from huf.api.v1.errors import ValidationError

# One to three slash-separated parts. A part named `revisions` is reserved because the REST path
# `/config/bundles/<bundle>/revisions` would otherwise be ambiguous.
BUNDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,59}(/[A-Za-z0-9][A-Za-z0-9._-]{0,59}){0,2}$")
MAX_SOURCE_REF = 140


@dataclass(frozen=True)
class PlanOptions:
	bundle: str | None = None
	prune: bool = False
	prune_external: bool = False
	source_ref: str | None = None
	expected_revision: int | None = None
	full_check: bool = False  # run every kind's checks, even for resources the ledger shows unchanged
	takeover: bool = False  # move resources recorded under another bundle into this one (otherwise refused)

	def to_dict(self) -> dict:
		return {
			"full_check": self.full_check,
			"takeover": self.takeover,
			"bundle": self.bundle,
			"prune": self.prune,
			"prune_external": self.prune_external,
			"source_ref": self.source_ref,
			"expected_revision": self.expected_revision,
		}


def check_bundle_name(name, where: str = "bundle") -> str:
	if not isinstance(name, str) or not BUNDLE_RE.match(name) or "revisions" in name.split("/"):
		raise ValidationError(
			f"{where} must be 1-3 parts of letters, digits, . _ - separated by '/' "
			"(for example 'team/prod'); a part may not be 'revisions'."
		)
	return name


def _flag(form, *names) -> bool:
	for name in names:
		if form.get(name) not in (None, ""):
			value = form.get(name)
			if isinstance(value, str):
				return value.strip().lower() in ("1", "true", "yes", "on")
			return bool(value)
	return False


def _pick(form, *names):
	for name in names:
		if form.get(name) not in (None, ""):
			return form.get(name)
	return None


def resolve_bundle(manifests, requested) -> str | None:
	"""The request-level bundle, or the one every manifest names in `metadata.bundle`."""
	named = {m.bundle for m in manifests if m.bundle}
	if requested is not None:
		check_bundle_name(requested)
		if named - {requested}:
			raise ValidationError(f"metadata.bundle must match the request bundle '{requested}'.")
		return requested
	if len(named) > 1:
		raise ValidationError("Manifests name different bundles; send one bundle per request.")
	return next(iter(named), None)


def parse_options(form, manifests) -> PlanOptions:
	"""Read bundle, prune, source_ref and expected_revision (snake_case or camelCase) from a request body."""
	expected = _pick(form, "expected_revision", "expectedRevision")
	if expected is not None:
		if isinstance(expected, bool) or not str(expected).lstrip("-").isdigit():
			raise ValidationError("expected_revision must be an integer.")
		expected = int(expected)
	source_ref = _pick(form, "source_ref", "sourceRef")
	if source_ref is not None and (not isinstance(source_ref, str) or len(source_ref) > MAX_SOURCE_REF):
		raise ValidationError(f"source_ref must be a string of at most {MAX_SOURCE_REF} characters.")
	opts = PlanOptions(
		bundle=resolve_bundle(manifests, _pick(form, "bundle")),
		prune=_flag(form, "prune"),
		prune_external=_flag(form, "prune_external", "pruneExternal"),
		source_ref=source_ref,
		expected_revision=expected,
		full_check=_flag(form, "full_check", "fullCheck"),
		takeover=_flag(form, "takeover", "takeOver"),
	)
	if opts.takeover and not opts.bundle:
		raise ValidationError("takeover needs a bundle: it moves resources into that bundle.")
	if (opts.prune or opts.prune_external) and not opts.bundle:
		raise ValidationError("prune needs a bundle: it only removes resources recorded under that bundle.")
	if opts.prune_external and not opts.prune:
		raise ValidationError("prune_external only applies together with prune.")
	if opts.expected_revision is not None and not opts.bundle:
		raise ValidationError("expected_revision needs a bundle.")
	return opts
