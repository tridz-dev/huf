"""Image indexing on a live bench: proxy permissions, retrieval by caption words."""

import os

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge.api import images as img_api
from huf.ai.knowledge.indexer import _build_chunk_data, _run_ingestion_pipeline
from huf.ai.knowledge.retriever import images_for_result

CAPTION = "quarterly refund workflow diagram"


def _mk_user(email, roles):
	if not frappe.db.exists("User", email):
		u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "T", "send_welcome_email": 0})
		u.insert(ignore_permissions=True)
	u = frappe.get_doc("User", email)
	u.roles = []
	for r in roles:
		u.append("roles", {"role": r})
	u.save(ignore_permissions=True)


class TestImageIndexIntegration(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.source = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": "img-" + frappe.generate_hash(length=6),
				"knowledge_type": "sqlite_fts",
				"index_images": 1,
			}
		).insert(ignore_permissions=True)
		# 1x1 PNG
		png = bytes.fromhex(
			"89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
			"0000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082"
		)
		self.file = frappe.get_doc(
			{"doctype": "File", "file_name": "diagram.png", "content": png, "is_private": 1}
		).insert(ignore_permissions=True)
		self.inp = frappe.get_doc(
			{
				"doctype": "Knowledge Input",
				"knowledge_source": self.source.name,
				"input_type": "File",
				"file": self.file.file_url,
				"title": "diagram",
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _index_chunks(self):
		from huf.ai.knowledge.pipeline import runner

		self.source.append(
			"pipeline_stages", {"stage": "image_index", "phase": "enrich", "enabled": 1, "on_error": "fail"}
		)
		self.source.save(ignore_permissions=True)
		src = frappe.get_doc("Knowledge Source", self.source.name)
		from unittest.mock import patch

		def fake_extract(doc):
			import types

			return types.SimpleNamespace(text=CAPTION, title="diagram.png", metadata={}, character_count=len(CAPTION))

		with patch("huf.ai.knowledge.indexer._extract_text", fake_extract):
			pdoc, _ = _run_ingestion_pipeline(self.inp, src)
		return _build_chunk_data(self.inp, pdoc)

	def test_chunk_metadata_has_image_ref(self):
		chunks = self._index_chunks()
		meta = chunks[0]["metadata"]
		self.assertEqual(meta["modality"], "image")
		self.assertEqual(meta["image_ref"]["input"], self.inp.name)
		self.assertIn(CAPTION, meta["image_caption"])

	def test_proxy_source_reader_without_file_access(self):
		_mk_user("imgreader@example.com", ["Desk User"])
		frappe.set_user("imgreader@example.com")
		orig = frappe.has_permission

		def fake(doctype, ptype="read", doc=None, **kw):
			if doctype == "File":
				return False
			if doctype in ("Knowledge Source", "Knowledge Input"):
				return True
			return orig(doctype, ptype, doc=doc, **kw)

		from unittest.mock import patch

		with patch("frappe.has_permission", fake):
			img_api.get_image(self.inp.name)
		self.assertTrue(frappe.local.response.filecontent.startswith(b"\x89PNG"))

	def test_proxy_denied_user_gets_nothing(self):
		_mk_user("imgdenied@example.com", ["Desk User"])
		frappe.set_user("imgdenied@example.com")
		self.assertFalse(img_api.can_read_image(self.inp.name))
		with self.assertRaises(frappe.PermissionError):
			img_api.get_image(self.inp.name)
		meta = {"modality": "image", "image_ref": {"input": self.inp.name, "file": "d.png"}}
		self.assertEqual(images_for_result(meta, img_api.can_read_image), [])

	def test_proxy_requires_index_images_flag(self):
		frappe.db.set_value("Knowledge Source", self.source.name, "index_images", 0)
		with self.assertRaises(frappe.DoesNotExistError):
			img_api.get_image(self.inp.name)

	def test_proxy_unknown_input(self):
		self.assertFalse(img_api.can_read_image("nope-123"))
