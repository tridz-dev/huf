"""Line icons drawn for this library on a 24 px grid, chosen by name or from the words beside them."""

from __future__ import annotations

import re

from ._kit import Kit, S
from ._slots import Field, near

PATHS = {
	"alert": '<path d="M12 4 3 19.5h18L12 4z"/><path d="M12 10v4.5"/><path d="M12 17v.1"/>',
	"anchor": '<circle cx="12" cy="5" r="2"/><path d="M12 7v13"/><path d="M8 11h8"/><path d="M4 13c0 4 3.5 7 8 7s8-3 8-7"/>',
	"arrow": '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
	"award": '<circle cx="12" cy="9" r="5.5"/><path d="m8.5 13.5-1.5 7 5-2.5 5 2.5-1.5-7"/>',
	"bank": '<path d="M3 9.5 12 4l9 5.500H3z"/><path d="M6 10v7M10 10v7M14 10v7M18 10v7"/><path d="M3 20h18"/>',
	"bell": '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15L6 16z"/><path d="M10 20.500a2.2 2.2 0 0 0 4 0"/>',
	"bolt": '<path d="M13 3 5 13.500h6L10.5 21 19 10.500h-6L13 3z"/>',
	"book": '<path d="M12 6.500C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.500V5c-3-.5-6 0-8 1.500z"/><path d="M12 6.500v13"/>',
	"box": '<path d="m12 3 8 4.500v9L12 21l-8-4.500v-9L12 3z"/><path d="m4.5 7.7 7.5 4.3 7.5-4.3"/><path d="M12 12v8.5"/>',
	"building": '<path d="M5 20V4.500h9V20"/><path d="M14 10h5v10"/><path d="M8.5 8.500h2M8.5 12h2M8.5 15.500h2"/><path d="M3 20h18"/>',
	"calendar": '<rect x="4" y="5.5" width="16" height="15" rx="2"/><path d="M4 10h16M8.5 3v4M15.5 3v4"/>',
	"camera": '<path d="M4 8h3.500L9 5.500h6L16.5 8H20v11H4V8z"/><circle cx="12" cy="13" r="3.5"/>',
	"card": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3 10h18M7 15h3"/>',
	"chart": '<path d="M4 4v16h16"/><path d="M8.5 16v-4M12.5 16V8M16.5 16v-6"/>',
	"chat": '<path d="M4 5h16v11h-9l-4 4v-4H4V5z"/><path d="M8 9h8M8 12h5"/>',
	"check": '<path d="m5 12.5 4.5 4.500L19 7.5"/>',
	"clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.500V12l3 2"/>',
	"cloud": '<path d="M7 18.500a4 4 0 0 1-.5-8 6 6 0 0 1 11.5 1.3 3.4 3.4 0 0 1-.5 6.700H7z"/>',
	"code": '<path d="m8.5 7-5 5 5 5M15.5 7l5 5-5 5M13.5 4.500l-3 15"/>',
	"database": '<ellipse cx="12" cy="6" rx="7.5" ry="3"/><path d="M4.5 6v12c0 1.7 3.3 3 7.5 3s7.5-1.3 7.5-3V6"/><path d="M4.5 12c0 1.7 3.3 3 7.5 3s7.5-1.3 7.5-3"/>',
	"dot": '<circle cx="12" cy="12" r="3"/>',
	"download": '<path d="M12 4v11M7 10.500l5 5 5-5M4.5 20h15"/>',
	"drop": '<path d="M12 3.500c3.5 4 6 7 6 10.500a6 6 0 0 1-12 0c0-3.5 2.5-6.5 6-10.500z"/>',
	"eye": '<path d="M2.5 12C5 7.5 8.3 5.5 12 5.500s7 2 9.5 6.500c-2.5 4.5-5.8 6.5-9.5 6.500S5 16.5 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
	"factory": '<path d="M3.5 20V9.500l5 3.500V9.500l5 3.500V4h4l3 16h-17z"/><path d="M8 16.500h1M12.5 16.500h1"/>',
	"file": '<path d="M6 3.500h8l4.5 4.500v12.500H6v-17z"/><path d="M14 3.500V8h4.500M9 12.500h6M9 16h6"/>',
	"flag": '<path d="M5.5 21V4"/><path d="M5.5 5h12l-2.5 4 2.5 4h-12"/>',
	"folder": '<path d="M3.5 6h6l2 2.500h9V19h-17V6z"/>',
	"globe": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17"/><path d="M12 3.500c2.5 2.5 3.7 5.3 3.7 8.500S14.5 18 12 20.500C9.5 18 8.3 15.2 8.3 12S9.5 6 12 3.500z"/>',
	"grid": '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
	"heart": '<path d="M12 20C6 15.5 3.5 12.5 3.5 9a4.5 4.5 0 0 1 8.5-2 4.5 4.5 0 0 1 8.5 2c0 3.5-2.5 6.5-8.5 11z"/>',
	"home": '<path d="m3.5 11.5 8.5-7.5 8.5 7.5"/><path d="M6 9.500V20h12V9.5"/><path d="M10 20v-5.500h4V20"/>',
	"inbox": '<path d="M4 13 6.5 5h11L20 13v6H4v-6z"/><path d="M4 13h5l1 2.500h4l1-2.500h5"/>',
	"key": '<circle cx="8" cy="15.5" r="4"/><path d="m11 12.5 8.5-8.500M16 7.500l2.5 2.5"/>',
	"layers": '<path d="m12 4 8.5 4.500L12 13 3.5 8.5 12 4z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.500M3.5 16.5 12 21l8.5-4.5"/>',
	"leaf": '<path d="M5 19C4 11 9 5 20 4.5 20 14 15 20 7.5 17"/><path d="M4.5 20.500C7 15.5 10 12.5 14 10.5"/>',
	"link": '<path d="M10 14a4 4 0 0 0 6 .3l3-3a4 4 0 0 0-5.7-5.700L12 7"/><path d="M14 10a4 4 0 0 0-6-.3l-3 3a4 4 0 0 0 5.7 5.700L12 17"/>',
	"list": '<path d="M9 6.500h11M9 12h11M9 17.500h11"/><path d="M4.5 6.500h.1M4.5 12h.1M4.5 17.500h.1"/>',
	"lock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.500V8a4 4 0 0 1 8 0v2.500M12 14.500v2"/>',
	"mail": '<rect x="3" y="5.5" width="18" height="13.5" rx="2"/><path d="m3.5 7 8.5 6.500L20.5 7"/>',
	"minus": '<path d="M6 12h12"/>',
	"phone": '<path d="M5 4h4l1.5 4.5-2 1.500c1 2.3 2.8 4.2 5.5 5.500l1.5-2L20 15v4c0 .7-.5 1.2-1.2 1.200C11 20 4 13 3.8 5.2 3.8 4.5 4.3 4 5 4z"/>',
	"pin": '<path d="M12 21c-4.5-4.7-7-8-7-11.200a7 7 0 0 1 14 0C19 13 16.5 16.3 12 21z"/><circle cx="12" cy="10" r="2.5"/>',
	"plug": '<path d="M9 3.500v5M15 3.500v5M6.5 8.500h11V12a5.5 5.5 0 0 1-11 0V8.500z"/><path d="M12 17.500V21"/>',
	"plus": '<path d="M12 5v14M5 12h14"/>',
	"receipt": '<path d="M6 3.500h12v17l-2.4-1.7-2.4 1.700L12 19.300l-1.2 1.2-2.4-1.700L6 20.500v-17z"/><path d="M9 8h6M9 11.500h6"/>',
	"refresh": '<path d="M19.5 11A7.7 7.7 0 0 0 5.5 8M4.5 13a7.7 7.7 0 0 0 14 3"/><path d="M5 4v4.500h4.500M19 20v-4.500h-4.5"/>',
	"route": '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H14a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h5.5"/>',
	"scale": '<path d="M12 4v16M7.5 20h9M5 7h14"/><path d="M5 7l-2.5 6.500a2.8 2.8 0 0 0 5 0L5 7zM19 7l-2.5 6.500a2.8 2.8 0 0 0 5 0L19 7z"/>',
	"search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/>',
	"server": '<rect x="4" y="4" width="16" height="7" rx="1.5"/><rect x="4" y="13" width="16" height="7" rx="1.5"/><path d="M7.5 7.500h.1M7.5 16.500h.1M11 7.500h5M11 16.500h5"/>',
	"shield": '<path d="M12 3.5 19.5 6v5.500c0 4.5-3 7.5-7.5 9.5-4.5-2-7.5-5-7.5-9.500V6L12 3.500z"/><path d="m8.7 12 2.3 2.3 4.3-4.3"/>',
	"sliders": '<path d="M4 7.500h8M17 7.500h3M4 16.500h3M12 16.500h8"/><circle cx="14.5" cy="7.5" r="2.5"/><circle cx="9.5" cy="16.5" r="2.5"/>',
	"spark": '<path d="M12 3.5 14 10l6.5 2-6.5 2-2 6.500L10 14l-6.5-2L10 10l2-6.500z"/>',
	"sun": '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.400M18.4 5.6 17 7M7 17l-1.4 1.4"/>',
	"target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12v.1"/>',
	"terminal": '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="m7 9.5 3 2.5-3 2.500M12.5 15H17"/>',
	"tool": '<path d="M14.5 6.500a4.5 4.5 0 0 1 5.5-2l-2.7 2.7 1.5 1.500L21.5 6a4.5 4.5 0 0 1-6 5.500L7 20a2.1 2.1 0 0 1-3-3l8.5-8.500c-.2-.7 0-1.4.5-2z" transform="translate(-.8 .3)"/>',
	"truck": '<path d="M2.5 6h11.500v10.500H2.500V6z"/><path d="M14 10h4l3.5 3.500v3H14V10z"/><circle cx="7" cy="17.5" r="2"/><circle cx="17.5" cy="17.5" r="2"/>',
	"user": '<circle cx="12" cy="8" r="4"/><path d="M4.5 20.500c.7-4 3.5-6 7.5-6s6.8 2 7.5 6"/>',
	"users": '<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 19.500c.5-3.5 3-5.5 6.5-5.500s6 2 6.5 5.5"/><path d="M15.5 5.200a3.5 3.5 0 0 1 0 6.600M17.5 14.300c2.2.6 3.6 2.3 4 5.2"/>',
	"wallet": '<path d="M4 7.500h16v12H4v-12z"/><path d="M4 7.5 15.5 4v3.500M20 11.500h-4.500a2 2 0 0 0 0 4H20"/>',
}  # fmt: skip
NAMES = tuple(PATHS)

# first match wins, so the more telling words come first
WORDS = (
	("shield", r"secur|complian|protect|insur|safe|warrant|guarant|risk|cover"),
	("scale", r"legal|law|dispute|litigat|contract|govern|polic(y|ies)|regulat"),
	("receipt", r"invoic|bill|receipt|expens|tax|vat|quot(e|ation)"),
	("card", r"payment|pay\b|paid|checkout|subscription|card"),
	("bank", r"bank|treasur|ledger|account(s|ing|ant)|audit|financ|payroll"),
	("wallet", r"cost|budget|price|pricing|spend|cash|money|saving"),
	("route", r"rout(e|es|ing)|journey|workflow|handover|pipeline|onboard"),
	("truck", r"deliver|driver|fleet|van\b|vehicle|dispatch|ship(ping|ment)|freight|haul|transport|logistic"),
	("anchor", r"port\b|marine|vessel|harbou?r|maritime"),
	("box", r"inventor|stock|warehouse|parcel|package|order|product|parts?\b|suppl(y|ies)|procure"),
	("calendar", r"schedul|calendar|book(ing)?|appointment|shift|roster|plan(s|ning)?\b|event|day\b|week"),
	("clock", r"time|hour|minute|deadline|late\b|fast|quick|real.?time|live"),
	("bell", r"alert|notif|remind|warn|escalat"),
	("chat", r"chat|messag|conversation|reply|repl(y|ies)|comment|support|help|sms"),
	("inbox", r"inbox|request|ticket|queue|triage"),
	("mail", r"e?mail|newsletter|letter"),
	("phone", r"phone|call|mobile"),
	("chart", r"report|analy|insight|dashboard|metric|forecast|trend|statistic|performance|measur"),
	("terminal", r"command|cli\b|terminal|shell|deploy"),
	("code", r"api|sdk|developer|code|engineer(s|ing)?|software|script|webhook"),
	("database", r"data|record|storage|migrat|backup|sync"),
	("server", r"server|infrastructure|hosting|on.?prem|uptime"),
	("cloud", r"cloud|region"),
	("plug", r"integrat|connect|plugin|extension|import"),
	("lock", r"permission|access|privacy|private|encrypt|role"),
	("key", r"sign.?on|sso|login|password|key"),
	("users", r"team|people|staff|customer|client|hr\b|hiring|recruit|talent|community|colleague|guest|crew"),
	("user", r"profile|person|member|contact|advis"),
	("pin", r"map|location|site|address|place|stop|local|area|office"),
	("globe", r"global|international|world|language|country|countries|export|web"),
	("building", r"propert|building|real estate|facilit|construct|corporate|tenant"),
	("factory", r"factory|manufactur|plant|industr|production"),
	("home", r"home|house|resident|rental"),
	("tool", r"repair|mainten|install|service|fix|equipment|tool|setup|set.?up"),
	("file", r"document|form|file|paper|template|proof|certificate|signature"),
	("folder", r"project|archive|librar"),
	("search", r"search|find|discover|research|inspect|survey"),
	("check", r"approv|quality|check|test|complete|verif|done"),
	("sliders", r"control|custom|configur|setting|adjust|rule"),
	("refresh", r"automat|recurr|repeat|renew|update|return"),
	("leaf", r"sustain|energy|environment|carbon|green|garden|farm|food"),
	("sun", r"solar|weather|climate|summer"),
	("drop", r"water|clean|fluid|oil"),
	("heart", r"health|care|clinic|patient|wellbeing"),
	("book", r"train|learn|course|guide|education|school|teach|knowledge"),
	("award", r"award|accredit|standard|iso\b|best"),
	("target", r"goal|strateg|target|focus|market|sales|lead(s)?\b|growth"),
	("eye", r"visib|monitor|watch|review|view|see\b|preview"),
	("layers", r"design|brand|layer|version|architect"),
	("bolt", r"power|electric|instant|speed|energy"),
	("list", r"list|task|step|menu|item"),
	("grid", r"overview|board|home page|app(s)?\b|modul"),
)  # fmt: skip
_COMPILED = tuple((name, re.compile(rf"\b(?:{words})", re.I)) for name, words in WORDS)
_PLAIN = ("layers", "target", "grid", "spark", "flag", "sliders", "eye", "list")


def icon_slot() -> Field:
	def parse(value, path, error):
		if value in PATHS:
			return value
		error(path, "unknown_icon", f"'{value}' is not an icon.", fix=near(value, PATHS) or "Leave it out to have one chosen.", allowed=list(NAMES))
		return "dot"

	return Field(parse, "icon name; left out, one is chosen from the words")


def pick(*texts: str | None, used: set[str] | None = None, plain: bool = True) -> str | None:
	"""The icon the words suggest: the title counts before the body, and no icon is used twice while others fit."""
	used = used if used is not None else set()
	for text in texts:
		for name, words in _COMPILED:
			if name not in used and words.search(text or ""):
				used.add(name)
				return name
	if not plain:
		return None
	name = next((n for n in _PLAIN if n not in used), "dot")
	used.add(name)
	return name


def choose(items: list[dict], title: str = "title", body: str = "body") -> list[str]:
	"""One icon per item of a list; names given in the spec are kept."""
	used = {item["icon"] for item in items if item.get("icon")}
	return [item.get("icon") or pick(item.get(title), item.get(body), used=used) for item in items]


def svg(name: str, stroke: str = "1.75") -> str:
	return (
		'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="100%" height="100%" fill="none" stroke="currentColor" '
		f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{PATHS[name]}</svg>'
	)


def icon(k: Kit, path: str, name: str, size: int = 24, colour: str | None = None, stroke: str = "1.75", style=None) -> dict:
	"""An icon as Builder's own inline SVG block, coloured by its text colour."""
	look = S(width=f"{size}px", height=f"{size}px", flexShrink="0", display="block", color=colour or k.tone["accent"])
	return k.node(path, "div", look | style, html=svg(name, stroke), custom={"aria-hidden": "true"}, name=f"Icon {name}")
