"""Tests for the v1 knowledge source / bulk-ingestion endpoints.

Unit classes mock the engine; `TestKnowledgeEndpointsLive` needs a bench site.
"""

import uuid
from unittest.mock import patch

import frappe
import pytest
from frappe.tests import IntegrationTestCase

from huf.ai.decision.tests._helpers import unthrottled_users
from huf.api.v1 import registry
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import knowledge as k
from huf.api.v1.errors import (
	AuthorizationError,
	ConflictError,
	NotFoundError,
	ValidationError,
)


def _ctx(scopes=None, user="Administrator"):
	return RequestContext(
		user=user, auth_mode=AuthMode.API_KEY if scopes is not None else AuthMode.SESSION,
		credential_scopes=scopes,
	)


def _form(**kw):
	frappe.local.form_dict = frappe._dict(kw)


class TestRoutesAndScopes:
	@pytest.mark.parametrize(
		("path", "method", "op", "scope"),
		[
			("knowledge/sources", "GET", "listKnowledgeSources", "knowledge:read"),
			("knowledge/sources", "POST", "createKnowledgeSource", "knowledge:write"),
			("knowledge/sources/s1", "GET", "getKnowledgeSource", "knowledge:read"),
			("knowledge/sources/s1/imports", "POST", "startKnowledgeImport", "knowledge:write"),
			("knowledge/sources/s1/search", "POST", "searchKnowledgeSource", "knowledge:read"),
			("knowledge/imports/i1", "GET", "getKnowledgeImport", "knowledge:read"),
			("knowledge/imports/i1/cancel", "POST", "cancelKnowledgeImport", "knowledge:write"),
		],
	)
	def test_route_registered_with_scope(self, path, method, op, scope):
		route, _ = registry.match(path, method)
		assert (route.operation_id, route.scope) == (op, scope)
		assert callable(route.resolve_handler())

	@pytest.mark.parametrize(
		("fn", "args"),
		[
			(k.handle_list_sources, ()),
			(k.handle_get_source, ("s1",)),
			(k.handle_get_import, ("i1",)),
			(k.handle_search_source, ("s1",)),
		],
	)
	def test_read_handlers_need_read_scope(self, fn, args):
		with pytest.raises(AuthorizationError):
			fn(_ctx(scopes=["knowledge:write"]), *args)

	@pytest.mark.parametrize(
		("fn", "args"),
		[
			(k.handle_create_source, ()),
			(k.handle_start_import, ("s1",)),
			(k.handle_cancel_import, ("i1",)),
		],
	)
	def test_write_handlers_need_write_scope(self, fn, args):
		with pytest.raises(AuthorizationError):
			fn(_ctx(scopes=["knowledge:read"]), *args)


class TestValidationAndMapping:
	def test_create_requires_name(self):
		_form()
		with pytest.raises(ValidationError):
			k.handle_create_source(_ctx())

	def test_create_rejects_credentialed_backend(self):
		_form(source_name="x", knowledge_type="pgvector")
		with pytest.raises(ValidationError, match="knowledge_type"):
			k.handle_create_source(_ctx())

	def test_create_rejects_bad_scope(self):
		_form(source_name="x", scope="Everyone")
		with pytest.raises(ValidationError, match="scope"):
			k.handle_create_source(_ctx())

	def test_start_import_requires_kind_and_config(self):
		_form(config={})
		with pytest.raises(ValidationError, match="source_kind"):
			k.handle_start_import(_ctx(), "s1")
		_form(source_kind="Zip")
		with pytest.raises(ValidationError, match="config"):
			k.handle_start_import(_ctx(), "s1")

	def test_search_requires_query_and_int_top_k(self):
		_form(query="  ")
		with pytest.raises(ValidationError, match="query"):
			k.handle_search_source(_ctx(), "s1")
		_form(query="q", top_k="abc")
		with pytest.raises(ValidationError, match="top_k"):
			k.handle_search_source(_ctx(), "s1")

	def test_frappe_errors_are_mapped(self):
		for raised, expected in (
			(frappe.PermissionError("no"), AuthorizationError),
			(frappe.DoesNotExistError("gone"), NotFoundError),
			(frappe.ValidationError("<b>bad</b>"), ValidationError),
		):
			with pytest.raises(expected):
				with k._frappe_errors():
					raise raised

	def test_validation_message_has_html_stripped(self):
		with pytest.raises(ValidationError) as exc:
			with k._frappe_errors():
				raise frappe.ValidationError("<b>bad</b> shape")
		assert exc.value.message == "bad shape"

	def test_start_import_conflicts_when_active(self):
		_form(source_kind="Zip", config={"file": "f"})
		with (
			patch.object(k, "_readable_source", return_value={}),
			patch.object(frappe.db, "exists", return_value="ING-00001"),
		):
			with pytest.raises(ConflictError):
				k.handle_start_import(_ctx(), "s1")

	def test_start_import_delegates_and_maps_permission_denied(self):
		_form(source_kind="Directory", config={"path": "/etc"})
		with (
			patch.object(k, "_readable_source", return_value={}),
			patch.object(frappe.db, "exists", return_value=None),
			patch(
				"huf.ai.knowledge.bulk_sources_api.start_import",
				side_effect=frappe.PermissionError("Only a System Manager"),
			),
		):
			with pytest.raises(AuthorizationError):
				k.handle_start_import(_ctx(), "s1")

	def test_start_import_shape(self):
		_form(source_kind="Zip", config={"file": "f"})
		with (
			patch.object(k, "_readable_source", return_value={}),
			patch.object(frappe.db, "exists", return_value=None),
			patch(
				"huf.ai.knowledge.bulk_sources_api.start_import",
				return_value={"ingestion": "ING-1", "status": "Scanning", "source_kind": "Zip"},
			),
		):
			out = k.handle_start_import(_ctx(), "s1")
		assert out == {"id": "ING-1", "source_id": "s1", "status": "Scanning", "source_kind": "Zip"}

	def test_source_shape_never_exposes_connection_fields(self):
		shape = k._source_shape(frappe._dict(name="a", pgvector_password="x", advanced_config="{}"))
		assert "pgvector_password" not in shape and "advanced_config" not in shape
		assert not (set(k._SOURCE_FIELDS) & {"pgvector_password", "advanced_config", "pgvector_host"})

	def test_page_is_capped(self):
		_form(limit="9999", offset="-4")
		assert k._page() == (k.MAX_PAGE_LENGTH, 0)
		_form(limit="x", offset="y")
		assert k._page() == (k.MAX_PAGE_LENGTH, 0)


class TestKnowledgeEndpointsLive(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.ctx = _ctx()
		self._created = []

	def tearDown(self):
		# cancel_ingestion commits, so rollback alone cannot clean up.
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for src in self._created:
			frappe.db.delete("Knowledge Ingestion", {"knowledge_source": src})
			frappe.db.delete("Knowledge Source", {"name": src})
		frappe.db.commit()

	def _create(self, name=None):
		_form(source_name=name or f"T07PR3 {uuid.uuid4().hex[:8]}", description="d")
		out = k.handle_create_source(self.ctx)
		self._created.append(out["id"])
		return out

	def test_duplicate_source_name_conflicts(self):
		src = self._create()
		_form(source_name=src["id"])
		with pytest.raises(ConflictError):
			k.handle_create_source(self.ctx)

	def test_create_list_get_roundtrip(self):
		src = self._create("T07PR3 named")
		assert src["knowledge_type"] == "sqlite_fts" and src["name"] == "T07PR3 named"
		assert k.handle_get_source(self.ctx, src["id"])["id"] == src["id"]
		_form(limit="50")
		ids = [s["id"] for s in k.handle_list_sources(self.ctx)["sources"]]
		assert src["id"] in ids

	def test_get_missing_source_is_not_found(self):
		with pytest.raises(NotFoundError):
			k.handle_get_source(self.ctx, "does-not-exist")

	@staticmethod
	def _drop_user(email):
		frappe.set_user("Administrator")
		frappe.delete_doc("User", email, force=True, ignore_permissions=True, ignore_missing=True)

	def test_unprivileged_user_cannot_see_or_create(self):
		src = self._create()
		email = "t07pr3-nobody@example.com"
		if not frappe.db.exists("User", email):
			with unthrottled_users():
				frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": "N", "send_welcome_email": 0, "roles": []}
				).insert(ignore_permissions=True)
			self.addCleanup(self._drop_user, email)
		frappe.set_user(email)
		with pytest.raises(NotFoundError):
			k.handle_get_source(_ctx(user=email), src["id"])
		_form(source_name="nope")
		with pytest.raises(AuthorizationError):
			k.handle_create_source(_ctx(user=email))

	def test_start_import_rejects_unknown_kind_and_bad_config(self):
		src = self._create()
		_form(source_kind="Bogus", config={})
		with pytest.raises(ValidationError):
			k.handle_start_import(self.ctx, src["id"])
		_form(source_kind="Upload", config={"files": []})
		with pytest.raises(ValidationError):
			k.handle_start_import(self.ctx, src["id"])

	def test_directory_outside_roots_is_denied(self):
		src = self._create()
		_form(source_kind="Directory", config={"path": "/etc"})
		with patch.dict(frappe.conf, {"huf_bulk_directory_roots": []}):
			with pytest.raises(AuthorizationError):
				k.handle_start_import(self.ctx, src["id"])

	def test_start_progress_and_cancel(self):
		src = self._create()
		f = frappe.get_doc(
			{
				"doctype": "File", "file_name": "t07pr3.txt", "content": "hello knowledge world",
				"is_private": 1,
			}
		).insert()
		_form(source_kind="Upload", config={"files": [f.name]})
		with patch("frappe.enqueue"):  # keep the scan job out of the test; header is real
			started = k.handle_start_import(self.ctx, src["id"])
		assert started["status"] == "Scanning"

		# one active import per source -> conflict
		with patch("frappe.enqueue"):
			with pytest.raises(ConflictError):
				k.handle_start_import(self.ctx, src["id"])

		_form()
		status = k.handle_get_import(self.ctx, started["id"])
		assert status["status"] == "Scanning" and status["source_id"] == src["id"]
		assert status["progress"] == 0
		assert "source_config" not in status

		cancelled = k.handle_cancel_import(self.ctx, started["id"])
		assert cancelled["status"] == "Cancelled"
		with pytest.raises(ConflictError):
			k.handle_cancel_import(self.ctx, started["id"])
		assert k.handle_get_import(self.ctx, started["id"])["status"] == "Cancelled"

	def test_get_missing_import_not_found(self):
		with pytest.raises(NotFoundError):
			k.handle_get_import(self.ctx, "ING-99999999")
		with pytest.raises(NotFoundError):
			k.handle_cancel_import(self.ctx, "ING-99999999")

	def test_search_empty_source_returns_no_results(self):
		src = self._create()
		_form(query="hello", top_k="3")
		out = k.handle_search_source(self.ctx, src["id"])
		assert out["results"] == [] and out["source_id"] == src["id"]
