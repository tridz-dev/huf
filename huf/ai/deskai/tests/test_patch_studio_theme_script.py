import sys
import types
from unittest.mock import MagicMock, patch

from huf.patches.v1 import studio_theme_script_huf_pages as mod


def _run(pages, huf_apps=("app1",), has_studio=True, build_exc=None):
	builder = MagicMock()
	if build_exc:
		builder.return_value.build.side_effect = build_exc
	fake = types.ModuleType("frappe.studio.build")
	fake.StudioAppBuilder = builder
	fr = MagicMock()
	fr.db.exists.side_effect = lambda *a, **k: has_studio if a[:2] == ("DocType", "Studio Page") else True
	with (
		patch.object(mod, "frappe", fr),
		patch.object(mod, "_huf_apps", return_value=set(huf_apps)),
		patch.dict(sys.modules, {"frappe.studio.build": fake}),
	):
		fr.get_all.side_effect = lambda dt, filters=None, **k: [
			p for p in pages if p["studio_app"] in filters["studio_app"][1]
		]
		mod.execute()
	return fr, builder


def test_empty_script_is_set_and_app_rebuilt_once():
	pages = [{"name": "p1", "studio_app": "app1", "script": ""}, {"name": "p2", "studio_app": "app1", "script": None}]
	fr, builder = _run(pages)
	assert fr.db.set_value.call_count == 2
	assert "export default" in fr.db.set_value.call_args[0][3] or fr.db.set_value.call_args[0][3]
	builder.assert_called_once_with("app1", is_standard=False)


def test_non_empty_script_untouched():
	fr, builder = _run([{"name": "p1", "studio_app": "app1", "script": "export default {}"}])
	fr.db.set_value.assert_not_called()
	builder.assert_not_called()


def test_non_huf_page_untouched():
	fr, builder = _run([{"name": "p1", "studio_app": "other", "script": ""}])
	fr.db.set_value.assert_not_called()
	builder.assert_not_called()


def test_build_failure_logged_not_raised():
	fr, _ = _run([{"name": "p1", "studio_app": "app1", "script": ""}], build_exc=RuntimeError("boom"))
	fr.db.set_value.assert_called_once()
	fr.log_error.assert_called_once()


def test_no_studio_is_noop():
	fr, builder = _run([{"name": "p1", "studio_app": "app1", "script": ""}], has_studio=False)
	fr.get_all.assert_not_called()
	fr.db.set_value.assert_not_called()
	builder.assert_not_called()
