"""Real numbers. Needs a source, so nothing is invented."""

from html import escape

from .._grid import close
from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text

KIND = "stats"
ABOUT = "Real figures with a source. figures: the first one is much larger. ledger: ruled rows. band: up to four in one line on a dark band."
VARIANTS = ("figures", "ledger", "band")
ITEM = {"value": text(14, required=True, about="the figure"), "label": text(90, required=True)}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"items": many(ITEM, 2, 6),
	"source_note": text(160, required=True, about="where the figures come from; shown on the page"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "figures" and len(sec.get("items") or []) > 5:
		ctx.error(
			f"{ctx.path}.items", "bad_count", "figures takes 2 to 5.", fix="Use variant ledger for more."
		)
	if sec["variant"] == "band" and len(sec.get("items") or []) > 4:
		ctx.error(f"{ctx.path}.items", "bad_count", "band takes 2 to 4.", fix="Use variant ledger for more.")
	return sec


def _figure(k, i, value, step, width, colour=None):
	look = k.display(k.design.fit(value, step, width, 1), colour) | S(lineHeight="1", whiteSpace="nowrap")
	return k.node(f"{i}/value", "p", look, html=escape(value))


def compile(sec, ctx):
	k = Kit(sec, ctx)
	items = sec["items"]
	note = k.text("source", sec["source_note"], "small", style=S(paddingTop="28px"), muted=True)
	if sec["variant"] == "band":
		n = len(items)
		cells = [
			k.box(str(i), close(10) | rule("Top", k.tone["line"]) | S(paddingTop="22px"), [
				_figure(k, i, item["value"], "title", round(1140 / n) - 40), k.text(f"{i}/label", item["label"], "body", muted=True, style=S(maxWidth="26ch")),
			])
			for i, item in enumerate(items)
		]  # fmt: skip
		phone = fr(1, 1) if n % 2 == 0 and all(len(item["value"]) <= 7 for item in items) else fr(1)
		return k.section([k.intro(sec), k.box("list", k.grid(fr(*[1] * n), fr(1, 1) if n % 2 == 0 else fr(*[1] * n), phone), cells), note], label=None if sec.get("heading") else "Figures")
	if sec["variant"] == "ledger":
		rows = []
		for i, item in enumerate(items):
			row = (
				k.grid(fr(5, 7), fr(5, 7))
				| rule("Top", k.tone["line"])
				| S(paddingTop="18px", paddingBottom="18px", alignItems="baseline", _mobile={"rowGap": "4px"})
			)
			rows.append(
				k.box(
					str(i),
					row,
					[
						_figure(k, i, item["value"], "heading", 480),
						k.text(f"{i}/label", item["label"], "lead", muted=True),
					],
				)
			)
		table = k.box(
			"list", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), rows
		)
		return k.section([k.aside(sec, k.box("table", S(), [table, note]))])
	first = k.box(
		"0",
		k.stack("tight"),
		[
			_figure(k, 0, items[0]["value"], "poster", 640, k.tone["accent"]),
			k.text("0/label", items[0]["label"], "lead", style=S(maxWidth="26ch")),
		],
	)
	rest = [
		k.box(str(i), k.stack("tight") | rule("Top", k.tone["line"]) | S(rowGap="4px", paddingTop="18px"), [
			_figure(k, i, item["value"], "heading", 260), k.text(f"{i}/label", item["label"], "body", muted=True),
		])
		for i, item in enumerate(items[1:], 1)
	]  # fmt: skip
	side = k.box("rest", k.grid(fr(1, 1) if len(rest) > 1 else fr(1), None, fr(1)), rest)
	return k.section(
		[
			k.intro(sec),
			k.box("list", k.grid(fr(6, 6), fr(1)) | S(alignItems="end", columnGap="64px"), [first, side]),
			note,
		],
		label=None if sec.get("heading") else "Figures",
	)
