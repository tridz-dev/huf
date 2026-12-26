"""One valid sample per section kind and variant, and a stand-in for the engine's contexts."""

import hashlib

from huf.ai.deskai.builder_authoring import design
from huf.ai.deskai.builder_authoring.sections import REGISTRY

LINK = {"label": "Book a visit", "href": "/visit"}
IMAGE = {"src": "/files/workshop.jpg", "alt": "The workshop"}
PAIRS = [
	{"title": "Open workshop", "body": "Use our stands and tools."},
	{"title": "Test loop", "body": "Two kilometres along the quay."},
]
FIELDS = {
	"title": "title",
	"meta": ["brand", "year"],
	"summary": "about",
	"image": "cover",
	"facts": ["sku", "frame_size"],
}
LIST = {"mode": "list", "fields": FIELDS, "detail_route": "bikes/:bike"}
DETAIL = {"mode": "detail", "fields": FIELDS, "labels": {"sku": "SKU"}}

SAMPLES = {
	"nav": {"brand": "Harbour", "links": [LINK], "action": LINK},
	"footer": {"brand": "Harbour", "columns": [{"title": "Workshop", "links": [LINK]}], "legal": "Harbour Cycles"},
	"hero": {"heading": "Bikes fixed while you wait", "lead": "Four stands, no booking.", "actions": [LINK], "image": IMAGE},
	"page_header": {"heading": "Catalogue", "lead": "Every bike in stock."},
	"statement": {"text": "We repair what others throw away."},
	"features": {"heading": "What you find", "items": PAIRS},
	"showcase": {"items": [{"image": IMAGE, "title": "Hall"}, {"image": IMAGE, "title": "Garden", "href": "/garden"}]},
	"steps": {"heading": "Join", "items": PAIRS},
	"stats": {"items": [{"value": "1,240", "label": "bikes repaired"}, {"value": "40", "label": "wheels a week"}], "source_note": "2026 count"},
	"quotes": {"items": [{"text": "I rode home the same day.", "name": "Rita"}], "source_note": "Guest book"},
	"collection": {},
	"record_header": {"back": {"label": "All bikes", "href": "/bikes"}},
	"record_body": {},
	"facts": {"heading": "Details"},
	"pricing": {"tiers": [{"name": "Day", "price": "€4"}, {"name": "Year", "price": "€40", "featured": True, "action": LINK}]},
	"faq": {"heading": "Questions", "items": [{"question": "Dogs?", "answer": "Yes."}, {"question": "Food?", "answer": "No."}]},
	"team": {"items": [{"name": "Rita Leal", "role": "Mechanic", "image": IMAGE}]},
	"timeline": {"items": [{"date": "1954", "title": "Opened"}, {"date": "2019", "title": "New roof"}]},
	"contact_facts": {"email": "desk@harbourcycles.example", "phone": "+351 265 000 120", "address": "Rua 1\nSetúbal"},
	"form_link": {"heading": "Book a service", "label": "Book a service", "web_form": "Service Request"},
	"rich_text": {"heading": "Rules", "body": "## Hours\n\nWe **open** at 9.\n\n- Repairs\n- Rentals\n\n> Be kind."},
	"cta": {"heading": "Come by", "actions": [LINK]},
	"media": {"image": IMAGE, "caption": "The hall"},
	"not_found": {"actions": [LINK]},
	"product_ui": {
		"heading": "Track every repair", "lead": "One queue for the bench and the desk.", "action": LINK, "note": "Sample data",
		"screen": {"title": "Repair queue", "figures": [{"label": "Open jobs", "value": "12", "note": "this week"}]},
		"points": ["Booking by text", "Parts in stock"],
	},
	"logo_strip": {"heading": "Used by", "items": [{"name": "Harbour Cycles"}, {"name": "Quay Bakery"}]},
	"service_list": {
		"heading": "Services", "lead": "Bench work, by appointment.", "action": LINK,
		"items": [{"title": "Tune-up", "body": "Brakes, gears and chain.", "covers": ["Brakes", "Gears"]}, {"title": "Wheel build", "body": "Hand built to your rider.", "covers": ["Wheels"]}],
	},
	"comparison": {
		"heading": "Plans", "note": "Price list, 2026",
		"options": [{"name": "Day", "note": "€4"}, {"name": "Year", "note": "€40", "featured": True}],
		"rows": [{"label": "Repairs", "values": [True, True]}, {"label": "Loan bike", "values": ["Two days", "Always"]}],
	},
	"integrations": {
		"heading": "Works with", "action": LINK,
		"items": [{"name": "Stripe", "note": "takes payments"}, {"name": "Slack", "note": "sends alerts"}, {"name": "Calendar", "note": "books slots"}],
		"groups": [{"title": "Money", "names": ["Stripe"]}, {"title": "Chat", "names": ["Slack"]}],
	},
}  # fmt: skip
NEEDS_DETAIL = {"record_header", "record_body", "facts", "not_found"}


class Ctx:
	"""Both contexts of the engine contract in one."""

	def __init__(self, source=None, spec=None):
		self.source, self.design, self.page, self.index = source, design.resolve(spec), {}, 0
		self.path, self.errors, self.paths = "sections[0]", [], []

	def error(self, path, code, message, fix=None, allowed=None):
		self.errors.append({"path": path, "code": code, "message": message, "fix": fix, "allowed": allowed})

	def block(self, semantic_path, element, **kw):
		self.paths.append(semantic_path)
		return {
			"blockId": "h" + hashlib.sha256(semantic_path.encode()).hexdigest()[:10],
			"element": element,
			**kw,
		}


def sample(kind, variant):
	raw = {"kind": kind, "variant": variant, **SAMPLES[kind]}
	if (kind, variant) == ("quotes", "pair"):
		raw["items"] = raw["items"] * 2
	if (kind, variant) == ("features", "rows"):
		raw["items"] = [{**item, "image": IMAGE} for item in raw["items"]]
	if (kind, variant) == ("integrations", "list"):
		raw.pop("items")
	if (kind, variant) == ("integrations", "grid"):
		raw.pop("groups")
	if (kind, variant) == ("contact_facts", "offices"):
		raw["offices"] = [{"name": "Setúbal", "address": "Rua 1"}, {"name": "Lisbon", "note": "Head office", "address": "Av. 2"}]
	return raw


def cases():
	return [(kind, variant) for kind, module in REGISTRY.items() for variant in module.VARIANTS]


def compiled(kind, variant, spec=None, **extra):
	source = {"collection": LIST}.get(kind, DETAIL if kind in NEEDS_DETAIL else None)
	ctx = Ctx(source, spec)
	section = REGISTRY[kind].validate({**sample(kind, variant), **extra}, ctx)
	assert ctx.errors == [], (kind, variant, ctx.errors)
	return REGISTRY[kind].compile(section, ctx), ctx


def walk(block):
	yield block
	for child in block.get("children") or []:
		yield from walk(child)


def page(*sections):
	return [
		{
			"blockId": "root",
			"element": "div",
			"originalElement": "body",
			"baseStyles": {},
			"children": list(sections),
		}
	]
