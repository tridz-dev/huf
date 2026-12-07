"""The legacy Claimed -> outcome migration must not mislabel voice-revoked rows."""

# ruff: noqa: S101

from __future__ import annotations

from types import SimpleNamespace

import pytest

from huf.patches.v1 import deskai_approval_outcomes as patch


class FakeDB:
	def __init__(self, rows, targets):
		self.rows = {r["name"]: dict(r) for r in rows}
		self.targets = targets

	def exists(self, *a):
		return True

	def has_column(self, *a):
		return True

	def get_value(self, doctype, name, field):
		return self.targets.get((doctype, name))

	def sql(self, query, params=None, as_dict=False):
		if query.startswith("select"):
			return [r for r in self.rows.values() if r["status"] == "Claimed"]
		if "set status='Applied'" in query:
			self._move(params, "Applied")
		elif "set status='Invalidated'" in query:
			self._move(params, "Invalidated")
		elif "set status='Expired'" in query:
			for r in self.rows.values():
				if r["status"] == "Pending" and r["expires_at"] < params:
					r["status"] = "Expired"

	def _move(self, name, status):
		if self.rows[name]["status"] == "Claimed":
			self.rows[name]["status"] = status


def row(name, key, status="Claimed", **kw):
	return {
		"name": name,
		"idempotency_key": key,
		"target_doctype": "Task",
		"target_name": "T1",
		"expected_revision": "r1",
		"expires_at": 10**12,
		"status": status,
		**kw,
	}


@pytest.fixture
def run(monkeypatch):
	def go(rows, targets, times=1):
		db = FakeDB(rows, targets)
		monkeypatch.setattr(patch, "frappe", SimpleNamespace(db=db))
		for _ in range(times):
			patch.execute()
		return {n: r["status"] for n, r in db.rows.items()}

	return go


def test_voice_revoked_row_is_invalidated(run):
	assert run([row("a", "voice:s:c1")], {("Task", "T1"): "r1"}) == {"a": "Invalidated"}


def test_voice_row_with_missing_target_is_invalidated(run):
	assert run([row("a", "voice:s:c1")], {}) == {"a": "Invalidated"}


def test_genuinely_applied_voice_row_stays_applied(run):
	assert run([row("a", "voice:s:c1")], {("Task", "T1"): "r2"}) == {"a": "Applied"}


def test_non_voice_row_is_applied(run):
	assert run([row("a", "once-1")], {("Task", "T1"): "r1"}) == {"a": "Applied"}


def test_expired_pending_and_already_migrated_untouched(run):
	rows = [
		row("p", "k", status="Pending", expires_at=1),
		row("f", "k", status="Pending"),
		row("done", "voice:s:c", status="Applied"),
		row("inv", "voice:s:c", status="Invalidated"),
	]
	assert run(rows, {}) == {"p": "Expired", "f": "Pending", "done": "Applied", "inv": "Invalidated"}


def test_idempotent(run):
	rows = [row("a", "voice:s:c1"), row("b", "x")]
	assert run(rows, {}, times=2) == {"a": "Invalidated", "b": "Applied"}
