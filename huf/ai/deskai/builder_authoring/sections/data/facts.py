"""Label and value pairs, from the record or typed in."""

from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text
from .collection import field

KIND = "facts"
ABOUT = "Label and value pairs. Uses source.fields.facts of the record, or items when given."
VARIANTS = ("table", "strip")
FIELDS = {
	"heading": text(90),
	"items": many(
		{"label": text(50, required=True), "value": text(160, required=True)}, 1, 12, required=False
	),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if not sec.get("items") and not field(ctx.source, "facts"):
		ctx.error(ctx.path, "missing_slot", "facts needs items, or source.fields.facts on a detail page.")
	return sec


def _pairs(sec, source):
	"""(label, typed value or None, bound key or None)"""
	if sec.get("items"):
		return [(item["label"], item["value"], None) for item in sec["items"]]
	names = field(source, "facts") or []
	names = [names] if isinstance(names, str) else names
	labels = source.get("labels") or {}
	return [
		(labels.get(n) or n.replace("_", " ").capitalize(), None, f"record.fact_{i}")
		for i, n in enumerate(names, 1)
	]


def compile(sec, ctx):
	k = Kit(sec, ctx)
	strip = sec["variant"] == "strip"
	pairs = _pairs(sec, ctx.source)
	rows = []
	for i, (label, value, key) in enumerate(pairs):
		name = k.box(
			f"{i}/dt",
			S(),
			[k.text(f"{i}/label", label, "small" if strip else "body", "span", muted=True)],
			element="dt",
		)
		look = k.type("item" if strip else "body") | S(fontWeight=k.design.strong, overflowWrap="anywhere")
		if key:
			shown = k.node(f"{i}/value", "span", look, html="", bind={"innerHTML": key})
		else:
			shown = k.text(
				f"{i}/value", value, "item" if strip else "body", "span", S(fontWeight=k.design.strong)
			)
		data = k.box(f"{i}/dd", S(marginLeft="0px", minWidth="0px"), [shown], element="dd")
		if strip:
			row = rule("Top", k.tone["fg"], "2px") | S(paddingTop="14px", minWidth="0px")
		else:
			row = (
				k.grid(fr(5, 7), None, fr(5, 7))
				| rule("Top", k.tone["line"])
				| S(paddingTop="16px", paddingBottom="16px")
			)
		rows.append(k.box(str(i), row, [name, data], when=key))
	# counts that would leave one cell alone on the last row get another number of columns
	n = {5: 5, 6: 3, 9: 3, 10: 5}.get(len(rows), min(len(rows), 4))
	if strip and len(rows) % 2:
		rows[-1]["tabletStyles"]["gridColumnEnd"] = "span 2"
	look = (
		k.grid(fr(*[1] * n), fr(1, 1), fr(1, 1))
		if strip
		else S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"])
	)
	table = k.box("list", look | S(marginTop="0px", marginBottom="0px"), rows, element="dl")
	when = "found" if pairs and pairs[0][2] else None
	if strip:
		return k.section([k.intro(sec), table], when=when)
	return k.section([k.aside(sec, table)], when=when)
