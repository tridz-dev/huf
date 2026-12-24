"""Publishing and previewing a Builder draft checks its record sources again, for the user who asks now.

``HUF_TEST_SITE=<site> python -m pytest huf/ai/deskai/tests/test_builder_source_permissions.py``
"""

import json
from unittest import SkipTest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.deskai.builder_authoring import service
from huf.ai.deskai.builder_authoring.errors import BuilderError
from huf.ai.deskai.builder_authoring.store import preview

PAGE = "Builder Page"
DOCTYPE = "Huf Page Source Test"
ROLE = "Huf Page Source Reader"
AUTHOR = "huf-page-author@example.com"
OUTSIDER = "huf-page-outsider@example.com"
PARTIAL = "huf-page-partial@example.com"
ROUTE = "huf-page-source-test"
SECRET = "Visible only to readers"
SPEC = {
	"route": ROUTE,
	"title": "Source test",
	"archetype": "listing",
	"content": {"brand": "Test"},
	"source": {"doctype": DOCTYPE, "fields": {"title": "title"}, "public_filter": {"published": 1}},
}


def _drop():
	frappe.set_user("Administrator")
	frappe.db.commit()  # a fresh snapshot: deleting a user touches rows other sessions may have changed
	for name in frappe.get_all(PAGE, filters={"route": ["like", f"{ROUTE}%"]}, pluck="name"):
		frappe.delete_doc(PAGE, name, force=True, ignore_permissions=True)
	for email in (AUTHOR, OUTSIDER, PARTIAL):
		if name := frappe.db.get_value("User", {"email": email}, "name"):
			frappe.db.delete("User Permission", {"user": name})
			frappe.db.delete("Agent Tool Confirmation", {"user": name})
			frappe.delete_doc("User", name, force=True, ignore_permissions=True)
	frappe.delete_doc("DocType", DOCTYPE, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{DOCTYPE}`")
	frappe.delete_doc("Role", ROLE, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.commit()


class TestBuilderSourcePermissions(IntegrationTestCase):
	requires_site = True

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if "builder" not in frappe.get_installed_apps():
			raise SkipTest("needs Frappe Builder")
		_drop()
		cls.addClassCleanup(_drop)

		def make(doctype, **fields):
			return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True)

		make("Role", role_name=ROLE, desk_access=1)
		make(
			"DocType",
			name=DOCTYPE,
			module="Website",
			custom=1,
			autoname="prompt",
			fields=[
				{"fieldname": "title", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "published", "fieldtype": "Check", "label": "Published"},
			],
			permissions=[{"role": ROLE, "read": 1}, {"role": "System Manager", "read": 1, "create": 1}],
		)
		for name in ("source-one", "source-two"):
			make(DOCTYPE, __newname=name, title=SECRET, published=1)
		cls.users = {}
		for email, extra in ((AUTHOR, [ROLE]), (OUTSIDER, []), (PARTIAL, [ROLE])):
			roles = [{"role": role} for role in ("Website Manager", *extra)]
			cls.users[email] = make("User", email=email, first_name="Huf", send_welcome_email=0, roles=roles).name
		make("User Permission", user=cls.users[PARTIAL], allow=DOCTYPE, for_value="source-one")
		frappe.db.commit()

	def setUp(self):
		self._as(AUTHOR)
		self.made = service.create(SPEC)
		self.page = self.made["page"]

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.delete_doc(PAGE, self.page, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _as(self, email):
		frappe.set_user(self.users[email])

	def _revision(self):
		return service.read(self.page)["revision"]

	def _refused(self, call, *args):
		with self.assertRaises(BuilderError) as caught:
			call(*args)
		self.assertEqual(caught.exception.code, "source_not_permitted")
		self.assertIn(DOCTYPE, str(caught.exception))
		return str(caught.exception)

	def _set_script(self, script):
		"""The page as somebody left it who wrote the data script by hand."""
		frappe.db.set_value(PAGE, self.page, "page_data_script", script, update_modified=False)

	def test_publisher_without_read_permission_is_refused(self):
		self._as(OUTSIDER)
		self.assertIn("cannot read", self._refused(service.publish_review, self.page, self._revision()))
		self._refused(service.publish, self.page, self._revision(), self.made["digest"])
		self.assertFalse(frappe.db.get_value(PAGE, self.page, "published"))

	def test_publisher_who_misses_some_records_is_refused(self):
		self._as(PARTIAL)
		self.assertIn("hidden from you", self._refused(service.publish_review, self.page, self._revision()))
		self._refused(service.publish, self.page, self._revision(), self.made["digest"])

	def test_permission_lost_after_the_review_stops_the_publish(self):
		review = service.publish_review(self.page, self._revision())
		has_permission = frappe.has_permission

		def without_source(doctype, *args, **kwargs):
			return doctype != DOCTYPE and has_permission(doctype, *args, **kwargs)

		with patch.object(frappe, "has_permission", without_source):
			self._refused(service.publish, self.page, review["revision"], review["digest"])

	def test_preview_is_refused_and_not_rendered(self):
		self.assertIn("huf.ai.deskai", self.made["preview_url"])
		self.assertIn(SECRET.encode(), preview.page(self.page).data)
		for email in (OUTSIDER, PARTIAL):
			with self.subTest(user=email):
				self._as(email)
				with self.assertRaises(frappe.PermissionError) as caught:
					preview.page(self.page)
				self.assertIn(DOCTYPE, str(caught.exception))
				rendered = service.check(self.page)["rendered"]
				self.assertEqual((rendered["ok"], rendered["error"]), (False, "source_not_permitted"))

	def test_sources_in_changed_and_hand_written_scripts_count_too(self):
		scripts = (
			frappe.db.get_value(PAGE, self.page, "page_data_script") + "\n# edited\n",
			f'data.rows = frappe.get_all("{DOCTYPE}", fields=["title"])\n',
			f'data.rows = frappe.db.count(dt="{DOCTYPE}")\n',
			f'data.rows = frappe.db.sql("select title from `tab{DOCTYPE}`")\n',
		)
		for script in scripts:
			with self.subTest(script=script[-60:]):
				self._set_script(script)
				self._as(OUTSIDER)
				self._refused(service.publish_review, self.page, self._revision())
				self._as(AUTHOR)
				self.assertTrue(service.publish_review(self.page, self._revision())["exposure"]["unknown"])

	def test_page_without_records_needs_no_extra_permission(self):
		self._set_script(f'data.note = "{DOCTYPE}"\n')
		self._as(OUTSIDER)
		service.publish_review(self.page, self._revision())

	def test_a_user_who_reads_everything_can_publish(self):
		review = service.publish_review(self.page, self._revision())
		self.assertTrue(service.publish(self.page, review["revision"], review["digest"])["published"])

	def test_only_an_asked_for_publish_changes_the_home_page(self):
		def home():
			return frappe.db.get_single_value("Builder Settings", "home_page")

		before = home()
		frappe.db.savepoint("huf_home_test")
		try:
			review = service.publish_review(self.page, self._revision())
			self.assertFalse(review["becomes_home"])
			with patch.object(type(frappe.get_doc(PAGE, self.page)), "claim_site_root") as claim:
				live = service.publish(self.page, review["revision"], review["digest"])
			claim.assert_not_called()
			self.assertEqual((live["home"], home()), (False, before))
			review = service.publish_review(self.page, live["revision"], home=True)
			self.assertEqual((review["becomes_home"], review["replaces_live"]), (True, False))
			live = service.publish(self.page, live["revision"], review["digest"], home=True)
			self.assertEqual((live["home"], home()), (True, ROUTE))
		finally:
			frappe.db.rollback(save_point="huf_home_test")
			frappe.clear_document_cache("Builder Settings", "Builder Settings")
			frappe.cache.delete_key("home_page")

	def test_the_approver_is_told_why(self):
		from huf.ai.external.pages import gate, publish

		user = self.users[OUTSIDER]
		asked = {"arguments": {"surface": "builder", "page": self.page, "revision": self._revision()}}
		confirmation = frappe._dict(
			user=user, expires_at=frappe.utils.add_to_date(None, hours=1), raw_args=json.dumps(asked)
		)
		self._as(OUTSIDER)
		with patch.object(gate, "enabled", return_value=True), self.assertRaises(frappe.PermissionError) as caught:
			publish.recheck(confirmation, user)
		self.assertIn(f"{DOCTYPE}, which you cannot read", str(caught.exception))
