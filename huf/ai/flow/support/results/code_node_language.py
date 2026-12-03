# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Language rules for the ``code.run`` step (Python by default, JavaScript in the Docker provider)."""

from __future__ import annotations

import frappe
from frappe import _

#: Languages a step may be written in. Python is the default (a step without ``language`` is Python).
LANGUAGE_PYTHON = "python"
LANGUAGE_JAVASCRIPT = "javascript"
LANGUAGES = (LANGUAGE_PYTHON, LANGUAGE_JAVASCRIPT)
#: A JavaScript step only runs in the hardened Docker provider (no in-process JS sandbox exists).
JS_PROVIDER = "docker_local"

JS_SWITCH_OFF = _(
	"JavaScript code is turned off on this server. A server administrator has to turn it on first."
)
JS_PROFILE_NEEDS_CONTAINER = _(
	"A JavaScript step needs an execution profile that uses the docker_local provider."
)


def js_switch_on() -> bool:
	"""The site config switch ``huf_js_execution_enabled`` (default off) for JavaScript steps."""
	from huf.ai.tools.code_execution import _is_js_enabled

	return _is_js_enabled()


def language_of(config) -> str:
	"""The language of a step's config: ``python`` unless it says otherwise."""
	value = config.get("language") if isinstance(config, dict) else None
	return value if value else LANGUAGE_PYTHON


def js_profile_problem(profile_name) -> str | None:
	"""A plain sentence when a JavaScript step cannot use ``profile_name`` (it must be docker_local)."""
	provider = frappe.db.get_value("Execution Profile", profile_name, "provider") if profile_name else None
	if provider != JS_PROVIDER:
		return str(JS_PROFILE_NEEDS_CONTAINER)
	return None
