"""When a DeskAI request is about a website page in Frappe Builder, and what to tell the model then.

A public page (landing, pricing, about, "our website") goes to Builder. Apps, portals and explicit Studio
wording stay with Studio. Without Builder the Web Template tool is the fallback.
"""

from __future__ import annotations

import json
import re

import frappe

from huf.ai.skills.builtin import builder as builder_skill

READ_TOOLS = ("deskai_builder_inspect", "deskai_builder_check")
WRITE_TOOLS = ("deskai_propose_builder_page", "deskai_propose_builder_patch", "deskai_propose_builder_publish")
TOOLS = (*READ_TOOLS, *WRITE_TOOLS)
MAX_DIGEST = 4000
PAGE_DOCTYPE = "Builder Page"
COMMON_WORDS = frozenset({"web", "website", "site", "landing", "public", "new", "home", "about", "contact", "form"})

_SKILL = builder_skill.sections()
GUIDANCE = "\n\n".join(_SKILL[name] for name in ("routing", "authoring", "design", "editing", "publishing"))
FALLBACK_GUIDANCE = (
	"Frappe Builder is not installed on this site. Build a simple web page from a Web Template: call "
	"deskai_list_web_templates, then deskai_propose_web_page. Say once that installing Builder allows designed pages."
)

_STUDIO = (
	r"\b(?:in|with|using|via|through|by|frappe|huf) studio\b",
	r"\bstudio (?:apps?|pages?|drafts?|portals?|dashboards?|applications?)\b",
	r"\b(?:a|an|new) studio (?:[\w-]+ ){0,2}(?:page|site|website)\b",
)
_BUILDER = (r"\b(?:in|with|using|via|through|frappe) builder\b", r"\bbuilder (?:pages?|drafts?|sites?|websites?)\b")
# These always mean a website page; the _SITE words need a verb and no app wording beside them.
_PAGE = (r"\blanding ?pages?\b", r"\bpricing pages?\b", r"\bmarketing (?:web ?)?(?:sites?|pages?)\b")
_SITE = (
	r"\bweb ?pages?\b",
	r"\bweb ?sites?\b",
	r"\b(?:careers?|about(?: us)?|contact(?: us)?|faq|product|event|home|company|public|static) ?pages?\b",
	r"\bblog (?:pages?|articles?|index)\b",
)
# "Website" also names Frappe records; those requests are not about building a page.
_SITE_NOUN = r"\bweb ?sites? (?:settings?|users?|themes?|items?|managers?|slideshows?|scripts?|orders?|leads?|visitors?|traffic|sales|urls?|field)\b"
MAKE = r"\b(?:build|create|make|design|generate|write|draft|add|set up|edit|change|update|redesign|improve|publish|need|want)\b"
_APPISH = (r"\bstudio\b", r"\bweb ?apps?\b", r"\bportals?\b", r"\bapps?\b", r"\btrackers?\b", r"\bworkspaces?\b", r"\bdesk\b")
# "a landing page for our mobile app" is about the page; the app is only its subject.
_SUBJECT = r"\b(?:for|about|of|promoting|introducing) (?:(?:our|my|the|a|an|this|your) )?(?:[\w-]+ ){0,3}(?:apps?|portals?|trackers?|studio|desk)\b"
_TEMPLATE = r"\bweb templates?\b"


def _any(text: str, patterns) -> bool:
	return any(re.search(pattern, text) for pattern in patterns)


def installed() -> bool:
	try:
		from huf.ai.deskai.builder_authoring import availability

		return bool(availability.installed())
	except Exception:  # noqa: BLE001 - routing must never break a turn
		return False


def requested(prompt: str) -> bool:
	"""True when the user clearly wants a website page built, edited or published."""
	text = (prompt or "").lower()
	if _any(text, _STUDIO) or re.search(_TEMPLATE, text):
		return False
	if _any(text, _BUILDER) or _any(text, _PAGE):
		return True
	if not _any(re.sub(_SITE_NOUN, " ", text), _SITE) or not re.search(MAKE, text):
		return False
	return not _any(re.sub(_SUBJECT, " ", text), _APPISH)


def mixed(prompt: str) -> bool:
	"""True when the same request also asks for an app, so no tool may be held back."""
	text = re.sub(_SUBJECT, " ", (prompt or "").lower())
	return requested(prompt) and _any(text, _APPISH[1:])


def instructions(prompt: str, tool_names: set[str]) -> str:
	"""Guidance for a website request: static text first (it caches), then the untrusted site digest."""
	# With only Builder tools on offer the turn is about the open Builder page, whatever the words are.
	if not requested(prompt) and not (tool_names and tool_names <= set(TOOLS)):
		return ""
	if not installed():
		return FALLBACK_GUIDANCE if "deskai_propose_web_page" in tool_names else ""
	if not tool_names & set(WRITE_TOOLS):
		return ""
	digest = site_digest(prompt)
	return GUIDANCE + (f"\n\n{digest}" if digest else "")


def named_doctypes(prompt: str) -> list[str]:
	"""Up to three DocTypes whose name shares a word with the prompt; the service checks who may read them."""
	from huf.ai.deskai.tools.design_context import _tokens

	tokens = _tokens(prompt) - COMMON_WORDS
	names = frappe.get_all("DocType", filters={"istable": 0, "issingle": 0}, pluck="name", limit_page_length=0)
	scored = [(-len(set(re.findall(r"[a-z]{3,}", name.lower())) & tokens), len(name), name) for name in names]
	return [name for score, _, name in sorted(scored) if score][:3]


def site_digest(prompt: str) -> str:
	"""What the site already has, so the first call can be the proposal; "" on any failure."""
	from huf.ai.deskai.tools.design_context import clean, wrap_data

	try:
		from huf.ai.deskai.builder_authoring import service

		found = service.inspect(doctypes=named_doctypes(prompt) or None)
		return wrap_data([clean(json.dumps(found, ensure_ascii=False, default=str), MAX_DIGEST)])
	except Exception:  # noqa: BLE001 - the digest is an optimisation
		frappe.logger().debug("deskai builder digest skipped", exc_info=True)
		return ""
