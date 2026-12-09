"""Give Huf-generated Studio pages the dark-mode theme script when they have none.

Pages created before the theme script existed have an empty ``Studio Page.script`` and stay light.
A Studio App counts as Huf-generated when it owns a Huf-stamped Studio Component (generic actions or
lending controls) or a Huf Studio Action Spec row; those are the only durable markers Huf leaves.
Non-empty scripts are never touched. Affected apps are rebuilt once; a failed build is logged only.
"""

from pathlib import Path

import frappe

THEME_SCRIPT = Path(__file__).resolve().parents[2] / "ai" / "deskai" / "studio_authoring" / "components" / "theme_sync.js"
HUF_COMPONENT_IDS = ("huf_generic_actions", "huf_lending_controls")
SPEC_DOCTYPE = "Huf Studio Action Spec"


def _huf_apps() -> set[str]:
	apps = set(
		frappe.get_all("Studio Component", filters={"component_id": ["in", list(HUF_COMPONENT_IDS)]}, pluck="studio_app")
		if frappe.db.exists("DocType", "Studio Component")
		else []
	)
	if frappe.db.exists("DocType", SPEC_DOCTYPE):
		apps.update(frappe.get_all(SPEC_DOCTYPE, pluck="app"))
	return {a for a in apps if a}


def execute():
	if not frappe.db.exists("DocType", "Studio Page"):
		return
	apps = _huf_apps()
	if not apps:
		return
	script = THEME_SCRIPT.read_text(encoding="utf-8")
	pages = frappe.get_all("Studio Page", filters={"studio_app": ["in", sorted(apps)]}, fields=["name", "studio_app", "script"])
	touched: list[str] = []
	for page in pages:
		if (page.get("script") or "").strip():
			continue
		frappe.db.set_value("Studio Page", page["name"], "script", script, update_modified=False)
		if page["studio_app"] not in touched:
			touched.append(page["studio_app"])
	if not touched:
		return
	frappe.db.commit()
	_rebuild(touched)


def _rebuild(app_names: list[str]) -> None:
	for name in app_names:
		try:
			if not frappe.db.exists("Studio Page", {"studio_app": name, "published": 1}):
				continue
			from frappe.studio.build import StudioAppBuilder

			StudioAppBuilder(name, is_standard=False).build()
		except Exception:
			frappe.log_error(title=f"Studio theme script rebuild failed: {name}")
