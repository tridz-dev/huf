"""What the WhatsApp module plugs into core: the only module ``hooks.py`` names for these plug-in points.

* ``huf_template_lookup``: :func:`find_template`, :func:`list_templates` (both template stores; see
  ``template_access.lookup``)
* ``huf_api_v1_routes``: :func:`api_v1_routes` (``/gateways/{gateway}/templates...``; see ``template_access.routes``)
"""

from __future__ import annotations

from typing import Any


def find_template(gateway: str, name: str, language: str | None = None) -> dict[str, Any] | None:
	from huf.ai.whatsapp.template_access import lookup

	return lookup.find_template(gateway, name, language)


def list_templates(gateway: str, status: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
	from huf.ai.whatsapp.template_access import lookup

	return lookup.list_templates(gateway, status, name)


def api_v1_routes() -> tuple:
	from huf.ai.whatsapp.template_access.routes import api_v1_routes as routes

	return routes()
