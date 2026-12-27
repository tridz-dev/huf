# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""What Meta's Flow JSON validator rejects on a screen, as pure rules (no database, no network).

Used at plan time by the ``WhatsAppForm`` kind, so a form Meta would refuse is an error before anything is created, and by the
fake Graph API, so tests see the same refusals. The rules are the ones Meta documents: only ``SingleColumnLayout``, exactly one
Footer per screen (directly in the layout or inside its ``Form``), the Footer of a terminal screen completes the Flow (never navigates), the reserved screen id ``SUCCESS``, and
the label caps of the common inputs and the Footer. Anything Meta does not state is not invented here.
"""

from __future__ import annotations

RESERVED_SCREEN_ID = "SUCCESS"
FOOTER_LABEL_MAX = 35
LABEL_CAPS = {"TextInput": 20, "TextArea": 20, "Dropdown": 20, "RadioButtonsGroup": 30, "CheckboxGroup": 30, "DatePicker": 40}


def layout_problems(screen: dict) -> list[tuple[str, str, str]]:
	"""``(path below the screen, code, message)`` for a screen that has a ``layout`` object; pure."""
	found: list[tuple[str, str, str]] = []
	if screen.get("id") == RESERVED_SCREEN_ID:
		found.append(("id", "form.screen_id_reserved", "SUCCESS is a reserved screen id."))
	layout = screen.get("layout")
	if not isinstance(layout, dict):
		return found
	if layout.get("type") != "SingleColumnLayout":
		found.append(("layout/type", "form.layout_type", "A screen layout must be SingleColumnLayout."))
	children = layout.get("children")
	if not isinstance(children, list) or not children:
		return found + [("layout/children", "form.no_components", "A screen needs at least one component.")]
	flat = list(_components(children, "layout/children"))
	footers = [c for _path, c in flat if c.get("type") == "Footer"]
	if not footers:
		found.append(("layout/children", "form.no_footer", "A screen needs a Footer (the button that moves on or finishes)."))
	elif len(footers) > 1:
		found.append(("layout/children", "form.many_footers", "A screen can have only one Footer."))
	for path, child in flat:
		label, cap = child.get("label"), LABEL_CAPS.get(child.get("type"))
		if cap and isinstance(label, str) and len(label) > cap:
			found.append((f"{path}/label", "form.label_too_long", f"A {child['type']} label is at most {cap} characters."))
		if child.get("type") == "Footer":
			if isinstance(label, str) and len(label) > FOOTER_LABEL_MAX:
				found.append((f"{path}/label", "form.label_too_long", f"A Footer label is at most {FOOTER_LABEL_MAX} characters."))
			if screen.get("terminal") and (child.get("on-click-action") or {}).get("name") != "complete":
				found.append((f"{path}/on-click-action", "form.terminal_footer", "The Footer of a terminal screen must complete the Flow, not navigate."))
	return found


def _components(children: list, path: str):
	"""Every component of a screen, with its path: the layout's own children and those of a ``Form`` (Meta puts inputs and the Footer there)."""
	for j, child in enumerate(children):
		if not isinstance(child, dict):
			continue
		yield f"{path}/{j}", child
		if child.get("type") == "Form" and isinstance(child.get("children"), list):
			yield from _components(child["children"], f"{path}/{j}/children")
