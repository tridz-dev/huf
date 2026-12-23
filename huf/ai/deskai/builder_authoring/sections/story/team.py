"""People."""

from html import escape

from .._grid import columns_for, filled
from .._kit import Kit, S, corners, fr, rule
from .._screen import initials
from .._slots import check_section, describe, href, image, many, text

KIND = "team"
ABOUT = (
	"People. list: names set large in ruled rows, no pictures needed. portraits: a picture for every person. leaders: a "
	"compact row per person with initials or a small picture, for a board or partners."
)
VARIANTS = ("list", "portraits", "leaders")
PERSON = {
	"name": text(60, required=True),
	"role": text(90, required=True),
	"bio": text(260),
	"image": image(),
	"href": href(),
}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(PERSON, 1, 12)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "portraits":
		for i, person in enumerate(sec.get("items") or []):
			if not person.get("image"):
				ctx.error(
					f"{ctx.path}.items[{i}].image",
					"missing_slot",
					"portraits needs a picture for every person.",
					fix="Use variant list.",
				)
	return sec


def _contact(k, i, person):
	return (
		k.quiet(
			f"{i}/link",
			{"label": f"Contact {person['name'].split()[0]}", "href": person["href"]},
			step="small",
		)
		if person.get("href")
		else None
	)


def _leaders(k, sec, tag):
	items = sec["items"]
	grid, cells = filled(k, len(items), columns_for(len(items), 3), 2, 1)
	on = k.on("paper" if k.tone_name == "surface" else "surface" if k.tone_name == "paper" else k.tone_name)
	made = []
	for i, person in enumerate(items):
		size = S(width="64px", height="64px", flexShrink="0") | corners("0px" if k.design.radius == "0px" else "999px")
		if person.get("image"):
			face = k.picture(f"{i}/image", person["image"], "1 / 1", size)
		else:
			look = k.type("item") | size | S(display="flex", alignItems="center", justifyContent="center", backgroundColor=on.tone["bg"], color=on.tone["accent"], lineHeight="1")
			face = k.node(f"{i}/initials", "span", look, html=escape(initials(person["name"])), custom={"aria-hidden": "true"})
		say = k.box(f"{i}/say", k.stack("tight") | S(rowGap="2px"), [
			k.text(f"{i}/name", person["name"], "item", tag), k.text(f"{i}/role", person["role"], "small", muted=True), k.prose(f"{i}/bio", person.get("bio"), "small", "44ch", style=S(paddingTop="8px")), _contact(k, i, person),
		])  # fmt: skip
		made.append(k.box(str(i), S(display="flex", columnGap="20px", alignItems="flex-start", paddingTop="22px") | rule("Top", k.tone["line"]) | cells[i], [face, say], name=person["name"]))
	return k.section([k.intro(sec), k.box("list", grid, made)])


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	if sec["variant"] == "leaders":
		return _leaders(k, sec, tag)
	made = []
	for i, person in enumerate(sec["items"]):
		role = k.text(f"{i}/role", person["role"], "body", muted=True)
		bio = k.prose(
			f"{i}/bio", person.get("bio"), "small" if sec["variant"] == "portraits" else "body", "52ch"
		)
		if sec["variant"] == "portraits":
			say = k.box(
				f"{i}/say",
				k.stack("tight") | S(rowGap="2px", paddingTop="18px"),
				[k.text(f"{i}/name", person["name"], "item", tag), role, bio, _contact(k, i, person)],
			)
			made.append(
				k.box(str(i), S(minWidth="0px"), [k.picture(f"{i}/image", person["image"], "4 / 5"), say])
			)
			continue
		name = k.heading(f"{i}/name", person["name"], "subheading", tag, width=480, lines=2)
		line = (
			rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
			| S(alignItems="baseline", _mobile={"rowGap": "4px"})
		)
		more = (
			k.box(f"{i}/say", k.stack("tight"), [bio, _contact(k, i, person)])
			if bio or person.get("href")
			else None
		)
		made.append(k.box(str(i), k.grid(fr(5, 3, 4), fr(4, 6)) | line, [name, role, more]))
	if sec["variant"] == "portraits":
		n = min(len(made), 4) if len(made) != 6 else 3
		return k.section(
			[
				k.intro(sec),
				k.box(
					"list",
					k.grid(fr(*[1] * max(n, 3)), fr(1, 1), fr(1, 1))
					| k.gap("block", "rowGap")
					| S(_mobile={"columnGap": "16px"}),
					made,
				),
			]
		)
	return k.section(
		[
			k.intro(sec),
			k.box("list", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), made),
		]
	)
