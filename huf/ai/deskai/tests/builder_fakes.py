"""Test doubles for the Builder authoring engine: a scripted service and a minimal frappe."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

from huf.ai.deskai.action_policy import assert_binding_matches, build_binding

ACTOR = "editor@example.test"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00.000001"
SPEC = {"route": "courses", "title": "Evening courses", "archetype": "listing"}
EXPOSURE = {
	"doctype": "Course",
	"fields": ["title"],
	"filter": {"published": ["=", 1]},
	"matching_records": 3,
	"text": "Anyone can see Title of Course: records where published = 1 (3 now).",
}


class PermissionDenied(Exception):
	pass


class Invalid(Exception):
	pass


class Stale(Invalid):
	pass


def fake_service():
	service = Mock()
	service.validate.side_effect = lambda spec: {
		"ok": True,
		"errors": [],
		"digest": "d1",
		"exposure": dict(EXPOSURE),
		"findings": [{"code": "no_detail_page", "severity": "warning", "path": "source", "message": "No page."}],
		"outline": "h1a2 [nav]",
	}
	service.create.return_value = {
		"page": "page-1a2b",
		"title": "Evening courses",
		"route": "courses",
		"digest": "d1",
		"revision": REVISION,
		"published": False,
		"preview_url": "/api/method/builder.api.get_page_preview_html?page=page-1a2b",
		"editor_url": "/builder/page/page-1a2b",
	}
	service.patch.side_effect = lambda page, revision, ops, dry_run=False: {
		"revision": "r2",
		"digest": "d2",
		"diff": [{"op": "ops[0]", "block": "h1a2", "what": "text", "before": "Old", "after": "New"}],
		"findings": [],
	}
	service.publish_review.side_effect = lambda page, revision: {
		"page": page,
		"title": "Evening courses",
		"route": "courses",
		"digest": "d1",
		"revision": revision,
		"exposure": dict(EXPOSURE),
		"guest_visible": True,
		"becomes_home": False,
		"replaces_live": False,
		"preview_url": "/api/method/x",
	}
	service.publish.return_value = {"published": True, "route": "courses", "url": f"https://{SITE}/courses"}
	service.check.return_value = {"published": True, "rendered": {"ok": True}, "findings": []}
	service.read.return_value = {"page": "page-1a2b", "revision": REVISION, "outline": "h1a2 [nav]"}
	return service


def fake_frappe(allowed, *, path=""):
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions=json.dumps(list(allowed)),
		launcher_position="bottom-right",
		launcher_style="icon",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		policy_generation=4,
	)
	page = Mock(page_title="Evening courses", route="books", published=0)

	def throw(message, error=Invalid):
		raise error(message)

	return SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(site=SITE, request=SimpleNamespace(method="POST", path=path)),
		conf={},
		db=SimpleNamespace(get_value=Mock(), exists=Mock(return_value=False), commit=Mock()),
		page=page,
		settings=settings,
		get_doc=lambda doctype, name=None, for_update=False: page if doctype == "Builder Page" else settings,
		has_permission=Mock(return_value=True),
		log_error=Mock(),
		throw=throw,
		AuthenticationError=PermissionDenied,
		PermissionError=PermissionDenied,
		ValidationError=Invalid,
		TimestampMismatchError=Stale,
	)


def payload(kind, args, *, docname="page-1a2b", revision=REVISION, **extra):
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "ctx-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/app/builder-page",
			"doctype": "Builder Page",
			"docname": docname,
			"modified": revision,
		},
		"action": {
			"version": 1,
			"kind": kind,
			"target": {"doctype": "Builder Page", "docname": docname},
			"context_id": "ctx-1",
			"expected_revision": revision,
			"idempotency_key": "builder-1",
			"args": args,
		},
		**extra,
	}


class Claims:
	"""Approval store double with the real binding rules; only the database row is missing."""

	def __init__(self):
		self.issued = None
		self.outcomes = []
		self.unverified = []

	def _bind(self, action, generation):
		return build_binding(action, actor=ACTOR, site=SITE, policy_generation=generation, expires_at=2_000)

	def issue_approval(self, action, *, policy_generation):
		self.issued = self._bind(action, policy_generation)
		return "a" * 43

	def claim_approval(self, approval_id, action, *, policy_generation):
		assert_binding_matches(self.issued, self._bind(action, policy_generation), now=1_000)

	def mark_unverified(self, approval_id, code):
		self.unverified.append(code)

	def recorded_outcome(self, approval_id):
		claims = self

		class Outcome:
			def __enter__(self):
				return None

			def __exit__(self, kind, exc, tb):
				claims.outcomes.append("Failed" if kind else "Applied")

		return Outcome()
