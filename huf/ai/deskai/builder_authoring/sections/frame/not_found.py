"""What a visitor sees when the record in the address does not exist or is not public."""

from .._kit import Kit, S
from .._slots import check_section, describe, links, text

KIND = "not_found"
ABOUT = "Shown on a detail page only when the record is missing. Carries the h1 for that state."
VARIANTS = ("plain",)
FIELDS = {"heading": text(90), "body": text(240), "actions": links(2)}
SLOTS = describe(FIELDS)
DEFAULTS = {
	"heading": "We could not find that page",
	"body": "The address may be mistyped, or the entry is no longer published.",
}


def validate(raw, ctx):
	return DEFAULTS | check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	say = k.box("say", k.stack("gap") | S(maxWidth="860px"), [
		k.heading("heading", sec["heading"], "title", "h1", width=860),
		k.prose("body", sec["body"], "lead"),
		k.actions("actions", sec.get("actions")),
	])  # fmt: skip
	return k.section([say], when="missing" if (ctx.source or {}).get("mode") == "detail" else None)
