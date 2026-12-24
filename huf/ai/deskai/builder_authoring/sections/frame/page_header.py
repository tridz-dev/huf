"""Opening of an inner page. Carries the h1."""

from .._kit import Kit, S, Style, fr
from .._slots import COUNT, check_count, check_section, describe, links, text
from ..family import opening

KIND = "page_header"
ABOUT = "Opening of an inner page with the h1 and an optional lead."
VARIANTS = ("offset", "stacked", "band")
FIELDS = {
	"heading": text(100, required=True, about="page title"),
	"lead": text(300, about="what the page holds"),
	"actions": links(2),
	**COUNT,
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	check_count(sec, ctx)
	return sec


def compile(sec, ctx):
	variant = sec["variant"]
	k = Kit(sec, ctx)
	if k.family:
		return opening.page_header(k, sec)
	d = k.design
	actions = k.actions("actions", sec.get("actions"))
	count = k.count(sec)
	# the content that follows belongs to this title, so the bottom padding is short unless it is a band
	near = Style(
		*(
			{"paddingBottom": d.space("block" if variant != "band" else "section", at)}
			for at in ("desktop", "tablet", "mobile")
		)
	)
	if variant == "offset" and (sec.get("lead") or actions or count):
		head = k.heading("heading", sec["heading"], "display", "h1", width=790, lines=3)
		side = k.box(
			"side",
			k.stack() | S(paddingBottom="6px"),
			[k.prose("lead", sec.get("lead"), "lead", "40ch"), count, actions],
		)
		return k.section(
			[k.box("grid", k.grid(fr(8, 4), fr(1)) | S(alignItems="end"), [head, side])], style=near
		)
	head = k.heading("heading", sec["heading"], "display", "h1", width=1160, lines=2)
	lead = k.prose("lead", sec.get("lead"), "lead", "56ch", muted=variant != "band")
	return k.section([k.box("say", k.stack("gap"), [head, lead, count, actions])], style=near)
