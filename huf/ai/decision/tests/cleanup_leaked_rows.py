"""Remove test rows that earlier test runs committed to a development site.

Run on a dev site only, never on production data:

    bench --site <site> execute huf.ai.decision.tests.cleanup_leaked_rows.run            # dry run, prints counts
    bench --site <site> execute huf.ai.decision.tests.cleanup_leaked_rows.run --kwargs "{'apply': 1}"
    bench --site <site> execute huf.ai.decision.tests.cleanup_leaked_rows.run --kwargs "{'apply': 1, 'include_seeds': 1}"

A row is treated as test debris when any of these holds:

1. its name matches a fixture naming pattern (``PATTERNS``: "Test Api Deployment", "Eval Model",
   "TestProbeProvider<hash>", "dep-api-<hash>", ...);
2. it carries the ``huf-test-fixture`` tag, which the decision test package stamps on every
   row of the doctypes in ``TAGGED_DOCTYPES`` that a test run inserts (see ``tag_fixture_rows``);
3. it depends on debris: a deployment on a debris provider, AI Model or Decision Model, an AI Model
   of a debris provider, a Decision Model of a debris family, an Agent on a debris provider or
   AI Model, and so on. The closure is computed until nothing new is found.

Rows made by QA sessions and demos (``SEED_PATTERNS``, tag ``huf-seed``) are real-looking data that
a person may still want, so they are removed only with ``include_seeds=1``.

Decision Calls and Agent Runs are removed only when they belong to a removed row.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

TEST_TAG = "huf-test-fixture"
SEED_TAG = "huf-seed"

# Doctypes whose rows are tagged when inserted during a test run.
TAGGED_DOCTYPES = (
	"AI Provider",
	"AI Model",
	"Decision Model Class",
	"Decision Model Family",
	"Decision Model",
	"Decision Deployment",
	"Decision Policy",
	"Agent",
)

# (doctype, field, LIKE pattern) naming patterns of fixture rows.
PATTERNS: list[tuple[str, str, str]] = [
	("Decision Deployment", "deployment_name", "Test %"),
	("Decision Deployment", "deployment_name", "Eval Dep%"),
	("Decision Deployment", "deployment_name", "Wizard %"),
	("Decision Deployment", "deployment_key", "dep-api-%"),
	("Decision Deployment", "deployment_key", "dep-eval-%"),
	("Decision Deployment", "deployment_key", "test-%"),
	("Decision Model", "model_name", "Test %"),
	("Decision Model", "model_name", "Eval Model%"),
	("Decision Model", "model_name", "Wizard %"),
	("Decision Model", "model_key", "test-%"),
	("Decision Model Family", "family_name", "Test %"),
	("Decision Model Family", "family_name", "Eval Family%"),
	("Decision Model Class", "class_name", "Test %"),
	("Decision Model Class", "class_name", "Eval Class%"),
	("AI Model", "model_name", "test-%"),
	("AI Model", "model_name", "eval-ai%"),
	("AI Model", "model_name", "wizard-%"),
	("AI Provider", "provider_name", "Test%"),
	("AI Provider", "provider_name", "EvalProv%"),
	("AI Provider", "provider_name", "Wizard%"),
	("Decision Policy", "policy_name", "Test %"),
	("Decision Policy", "policy_name", "Eval Policy%"),
	("Decision Policy", "policy_name", "test-policy%"),
	("Decision Policy", "policy_name", "test_policy%"),
	("Decision Policy", "policy_name", "policy-_"),
	("Agent", "agent_name", "test-agent%"),
	("Agent", "agent_name", "Test %"),
	("Agent", "agent_name", "_Test%"),
	# Frappe's own test records (test_records.json), recreated by every `bench run-tests`.
	("AI Provider", "provider_name", "\\_Test%"),
	("AI Model", "model_name", "\\_Test%"),
	("Decision Model", "model_name", "\\_Test%"),
	("Decision Model", "model_key", "\\_test%"),
	("Decision Deployment", "deployment_name", "\\_Test%"),
	("Decision Policy", "policy_name", "\\_Test%"),
]

# Rows made by QA sessions and demos; removed only with include_seeds=1.
SEED_PATTERNS: list[tuple[str, str, str]] = [
	("Decision Deployment", "deployment_key", "reqa%"),
	("Decision Model", "model_key", "reqa%"),
	("Decision Model", "model_name", "reqa%"),
	("Decision Policy", "policy_name", "reqa%"),
	("Decision Policy", "policy_name", "qa-%"),
	("AI Provider", "provider_name", "reqa%"),
	("AI Provider", "provider_name", "FakeProvider%"),
	("AI Model", "model_name", "reqa%"),
]

# Delete order: dependants before the rows they link to.
ORDER = (
	"Agent",
	"Decision Deployment",
	"Decision Policy",
	"Decision Model",
	"Decision Model Family",
	"Decision Model Class",
	"AI Model",
	"AI Provider",
)


def tag_fixture_rows(tag: str = TEST_TAG) -> None:
	"""Stamp every row of ``TAGGED_DOCTYPES`` inserted from now on with ``tag``.

	Installed by the decision test package; harmless to call twice. Only active while
	``frappe.flags.in_test`` is set, so application code never pays for it.
	"""
	from frappe.model.document import Document

	if getattr(Document.insert, "_huf_fixture_tagger", False):
		return
	original = Document.insert

	def insert(self, *args, **kwargs):
		result = original(self, *args, **kwargs)
		if getattr(frappe.flags, "in_test", False) and self.doctype in TAGGED_DOCTYPES:
			try:
				from frappe.desk.doctype.tag.tag import add_tag

				add_tag(tag, self.doctype, self.name)
			except Exception:  # tagging must never fail a test
				pass
		return result

	insert._huf_fixture_tagger = True  # type: ignore[attr-defined]
	Document.insert = insert  # type: ignore[method-assign]


def _names(doctype: str, field: str, pattern: str) -> set[str]:
	if not frappe.db.exists("DocType", doctype) or not frappe.get_meta(doctype).has_field(field):
		return set()
	return set(frappe.get_all(doctype, filters={field: ["like", pattern]}, pluck="name", limit_page_length=0))


def _tagged(tag: str) -> dict[str, set[str]]:
	out: dict[str, set[str]] = {}
	if not frappe.db.exists("DocType", "Tag Link"):
		return out
	for row in frappe.get_all(
		"Tag Link", filters={"tag": tag}, fields=["document_type", "document_name"], limit_page_length=0
	):
		out.setdefault(row.document_type, set()).add(row.document_name)
	return out


def _linked(doctype: str, field: str, targets: set[str]) -> set[str]:
	"""Names of ``doctype`` rows whose Link ``field`` points into ``targets``."""
	if not targets or not frappe.db.exists("DocType", doctype) or not frappe.get_meta(doctype).has_field(field):
		return set()
	return set(frappe.get_all(doctype, filters={field: ["in", list(targets)]}, pluck="name", limit_page_length=0))


def _closure(found: dict[str, set[str]]) -> dict[str, set[str]]:
	"""Grow ``found`` with every row that depends on a row already in it, until stable."""
	links = (
		("Decision Deployment", "provider", "AI Provider"),
		("Decision Deployment", "ai_model", "AI Model"),
		("Decision Deployment", "decision_model", "Decision Model"),
		("AI Model", "provider", "AI Provider"),
		("Decision Model", "family", "Decision Model Family"),
		("Decision Model Family", "model_class", "Decision Model Class"),
		("Decision Policy", "default_model", "Decision Model"),
		("Agent", "provider", "AI Provider"),
		("Agent", "model", "AI Model"),
	)
	while True:
		grew = False
		for doctype, field, target in links:
			new = _linked(doctype, field, found.get(target, set())) - found.get(doctype, set())
			if new:
				found.setdefault(doctype, set()).update(new)
				grew = True
		if not grew:
			return found


def plan(include_seeds: int = 0) -> dict[str, set[str]]:
	"""Names of every row that would be removed, per doctype (nothing is deleted)."""
	found: dict[str, set[str]] = {}
	for doctype, field, pattern in PATTERNS + (SEED_PATTERNS if include_seeds else []):
		found.setdefault(doctype, set()).update(_names(doctype, field, pattern))
	for tag in (TEST_TAG, SEED_TAG) if include_seeds else (TEST_TAG,):
		for doctype, names in _tagged(tag).items():
			found.setdefault(doctype, set()).update(names)
	found = _closure(found)
	# Existing rows only, and only doctypes this tool knows how to delete.
	return {dt: names for dt in ORDER if (names := found.get(dt))}


def _dependent_rows(found: dict[str, set[str]]) -> dict[str, list[str]]:
	"""Decision Calls and Agent Runs that belong to a row about to be removed."""
	out: dict[str, list[str]] = {}
	calls = (
		_linked("Decision Call", "deployment", found.get("Decision Deployment", set()))
		| _linked("Decision Call", "policy", found.get("Decision Policy", set()))
		| _linked("Decision Call", "decision_model", found.get("Decision Model", set()))
	)
	if calls:
		out["Decision Call"] = sorted(calls)
	runs = _linked("Agent Run", "agent", found.get("Agent", set()))
	if runs:
		out["Agent Run"] = sorted(runs)
	return out


def _clear_policy_versions(policy: str) -> None:
	frappe.db.set_value("Decision Policy", policy, "current_version", None, update_modified=False)
	for version in frappe.get_all("Decision Policy Version", filters={"policy": policy}, pluck="name"):
		frappe.delete_doc("Decision Policy Version", version, force=True, ignore_permissions=True, ignore_missing=True)


@contextmanager
def _no_background_jobs():
	"""Deleting an Agent enqueues follow-up jobs; a busy shared queue rejects them (QueueOverloaded).

	Debris removal needs none of those jobs, so they are dropped for the duration of the run.
	"""
	originals = (frappe.enqueue, frappe.enqueue_doc)
	frappe.enqueue = lambda *a, **k: None
	frappe.enqueue_doc = lambda *a, **k: None
	try:
		yield
	finally:
		frappe.enqueue, frappe.enqueue_doc = originals


def tag_seed_rows() -> dict[str, int]:
	"""Tag existing QA/demo rows (``SEED_PATTERNS``) with ``huf-seed`` so ``include_seeds=1`` finds them by tag too.

	New seed helpers should call ``frappe.desk.doctype.tag.tag.add_tag(SEED_TAG, doctype, name)``.
	"""
	from frappe.desk.doctype.tag.tag import add_tag

	counts: dict[str, int] = {}
	already = _tagged(SEED_TAG)
	for doctype, field, pattern in SEED_PATTERNS:
		for name in _names(doctype, field, pattern) - already.get(doctype, set()):
			add_tag(SEED_TAG, doctype, name)
			already.setdefault(doctype, set()).add(name)
			counts[doctype] = counts.get(doctype, 0) + 1
	frappe.db.commit()
	return counts


def run(apply: int = 0, include_seeds: int = 0) -> dict:
	"""Print (and with apply=1 delete) leaked test rows; returns the counts per doctype."""
	frappe.only_for("System Manager")
	found = plan(include_seeds)
	dependents = _dependent_rows(found)
	counts = {dt: len(names) for dt, names in found.items()}
	counts.update({dt: len(names) for dt, names in dependents.items()})

	if not apply:
		print("would delete", counts)
		return counts

	with _no_background_jobs():
		return _apply(found, dependents, counts)


def _apply(found: dict[str, set[str]], dependents: dict[str, list[str]], counts: dict) -> dict:
	skipped = 0
	for dt in ("Decision Call", "Agent Run"):
		for name in dependents.get(dt, []):
			skipped += _delete(dt, name)
	frappe.db.commit()
	for doctype in ORDER:
		for name in sorted(found.get(doctype, ())):
			if doctype == "Decision Policy":
				_clear_policy_versions(name)
			skipped += _delete(doctype, name)
		frappe.db.commit()
	print("deleted", counts, f"({skipped} skipped)" if skipped else "")
	return counts


def _delete(doctype: str, name: str) -> int:
	try:
		frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, ignore_missing=True)
	except Exception as exc:  # a busy queue or a surviving link: report, keep going, re-run later
		frappe.db.rollback()
		print(f"skipped {doctype} {name}: {exc}")
		return 1
	return 0
