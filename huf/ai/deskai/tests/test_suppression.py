# ruff: noqa: S101

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from huf.ai.deskai import runtime_api, suppression

sup = suppression


def _settings(enabled=1, status="Suppression Verified"):
	return SimpleNamespace(enabled=enabled, cutover_status=status, save=lambda **_: None)


def _patch_settings(settings, doctypes=True):
	return (
		patch.object(sup.frappe.db, "exists", return_value=doctypes),
		patch.object(sup.frappe, "get_single", return_value=settings),
	)


def _run(settings, fn, *args):
	exists, get_single = _patch_settings(settings)
	with exists, get_single, patch.object(sup.frappe, "has_permission", return_value=True):
		return fn(*args)


def test_takeover_requires_enabled_and_verified():
	assert _run(_settings(), sup.takeover_active) is True
	assert _run(_settings(enabled=0), sup.takeover_active) is False
	assert _run(_settings(status="Cutover Required"), sup.takeover_active) is False


def test_takeover_false_when_doctype_missing():
	with patch.object(sup.frappe.db, "exists", return_value=False):
		assert sup.takeover_active() is False


def test_override_hides_legacy_enabled_during_takeover():
	assert _run(_settings(), sup.get_single_value, "DeskAI Settings", "enabled") == 0


def test_override_passes_through_when_not_in_takeover():
	with patch("frappe.client.get_single_value", return_value=1) as original:
		assert _run(_settings(enabled=0), sup.get_single_value, "DeskAI Settings", "enabled") == 1
	original.assert_called_once_with("DeskAI Settings", "enabled")


@pytest.mark.parametrize(("doctype", "field"), [("DeskAI Settings", "default_agent"), ("User", "enabled")])
def test_override_only_touches_legacy_enabled(doctype, field):
	with patch("frappe.client.get_single_value", return_value="x") as original:
		assert _run(_settings(), sup.get_single_value, doctype, field) == "x"
	original.assert_called_once_with(doctype, field)


def test_override_requires_permission_first():
	with (
		patch.object(sup.frappe, "has_permission", return_value=False),
		pytest.raises(sup.frappe.PermissionError),
	):
		sup.get_single_value("DeskAI Settings", "enabled")


def test_override_is_whitelisted_and_registered_in_hooks():
	from huf import hooks

	assert hooks.override_whitelisted_methods[sup.ORIGINAL_METHOD] == sup.OVERRIDE_METHOD
	assert sup.get_single_value in sup.frappe.whitelisted


def test_registered_check_flags_missing_or_shadowed_override():
	with patch.object(sup.frappe, "get_hooks", return_value={sup.ORIGINAL_METHOD: ["other.app.fn"]}):
		assert "not the effective override" in sup._check_override_registered()
	with patch.object(sup.frappe, "get_hooks", return_value={}):
		assert sup._check_override_registered()
	with patch.object(sup.frappe, "get_hooks", return_value={sup.ORIGINAL_METHOD: [sup.OVERRIDE_METHOD]}):
		assert sup._check_override_registered() is None


def test_effective_check_fails_when_handler_resolves_elsewhere():
	with patch.object(sup.frappe, "override_whitelisted_method", return_value="x.y"):
		assert "resolves" in sup._check_override_effective()


def test_effective_check_passes_with_forced_takeover_and_resets_flag():
	with (
		patch.object(sup.frappe, "override_whitelisted_method", return_value=sup.OVERRIDE_METHOD),
		patch.object(sup.frappe, "has_permission", return_value=True),
	):
		assert sup._check_override_effective() is None
	assert sup.frappe.flags.huf_deskai_force_takeover is False


def test_client_guard_check_finds_marker():
	assert sup._check_client_guard() is None


def test_verify_sets_verified_only_when_checks_pass():
	settings = _settings(enabled=1, status="Cutover Required")
	with patch.object(sup, "run_checks", return_value=[]):
		result = _run(settings, sup.verify_suppression)
	assert result["verified"] is True
	assert settings.cutover_status == "Suppression Verified"


def test_verify_downgrades_when_checks_fail():
	settings = _settings(status="Suppression Verified")
	with patch.object(sup, "run_checks", return_value=["broken"]):
		result = _run(settings, sup.verify_suppression)
	assert result == {"verified": False, "problems": ["broken"], "cutover_status": "Cutover Required"}
	assert settings.cutover_status == "Cutover Required"


def test_verify_skips_when_legacy_not_installed():
	settings = _settings(status="Cutover Required")
	exists, get_single = _patch_settings(settings, doctypes=False)
	with exists, get_single:
		assert sup.verify_suppression()["verified"] is False
	assert settings.cutover_status == "Cutover Required"


def test_after_migrate_is_registered_after_snapshot_patch():
	from huf import hooks

	hook = hooks.after_migrate
	assert hook.index("huf.ai.deskai.suppression.after_migrate") > hook.index(
		"huf.patches.v1.migrate_deskai_settings.execute"
	)


def test_boot_info_exposes_takeover_flag():
	boot = SimpleNamespace()
	with (
		patch.object(runtime_api.frappe.db, "exists", return_value=True),
		patch.object(runtime_api.frappe, "get_single", return_value=_settings()),
	):
		runtime_api.add_boot_info(boot)
	assert boot.huf_deskai_takeover is True
	assert boot.huf_deskai_available is True


def test_client_guard_check_reads_built_bundle_and_fails_without_marker(tmp_path):
	built = tmp_path / "assets" / "huf" / "dist" / "js" / "huf_deskai.bundle.X.js"
	built.parent.mkdir(parents=True)
	built.write_text("(()=>{})()")
	(tmp_path / "assets" / "assets.json").write_text(
		'{"huf_deskai.bundle.js": "/assets/huf/dist/js/huf_deskai.bundle.X.js"}'
	)
	with patch.object(sup.frappe, "local", SimpleNamespace(sites_path=str(tmp_path))):
		assert "no client-side suppression guard" in sup._check_client_guard()
		built.write_text(f"'{sup.CLIENT_GUARD_MARKER}'")
		assert sup._check_client_guard() is None


def test_conflicting_overrides_lists_other_apps_overriding_the_same_method():
	hooks = {sup.ORIGINAL_METHOD: ["other.app.fn", sup.OVERRIDE_METHOD]}
	with patch.object(sup.frappe, "get_hooks", return_value=hooks):
		assert sup.conflicting_overrides() == ["other.app.fn"]
	with patch.object(sup.frappe, "get_hooks", return_value={sup.ORIGINAL_METHOD: [sup.OVERRIDE_METHOD]}):
		assert sup.conflicting_overrides() == []
