"""Leads to an existing, published Web Form. No form is created and nothing is embedded."""

from .._kit import Kit, S, corners, fr
from .._slots import check_section, clean_href, describe, text

KIND = "form_link"
ABOUT = "Button that opens an existing published Web Form of this site."
VARIANTS = ("panel", "plain")
FIELDS = {
	"heading": text(90, required=True),
	"body": text(260),
	"label": text(40, required=True, about="button text, naming the action"),
	"web_form": text(140, required=True, about="name of the existing Web Form"),
	"route": text(200, about="address of the Web Form; filled in from web_form"),
	"note": text(160, about="what happens after sending"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec.get("route"):
		route = sec["route"] if sec["route"].startswith("/") else f"/{sec['route']}"
		sec["route"] = clean_href(route, f"{ctx.path}.route", ctx.error)
	return sec


def compile(sec, ctx):
	k = Kit(sec, ctx)
	route = sec.get("route") or "/" + sec["web_form"].lower().replace(" ", "-")
	link = {"label": sec["label"], "href": route}
	panel = sec["variant"] == "panel"
	on = k.on("ink" if k.tone_name != "ink" else "surface") if panel else k
	say = on.box(
		"say",
		on.stack(),
		[on.heading("heading", sec["heading"], width=640), on.prose("body", sec.get("body"), "lead", "46ch")],
	)
	act = on.box(
		"act",
		on.stack("tight") | S(alignItems="flex-start"),
		[on.button("action", link), on.prose("note", sec.get("note"), "small", "34ch")],
	)
	grid = on.grid(fr(8, 4), fr(1)) | S(alignItems="end")
	if panel:
		grid = grid | corners(k.design.radius) | S(
			backgroundColor=on.tone["bg"], color=on.tone["fg"], boxSizing="border-box",
			paddingTop="56px", paddingBottom="56px", paddingLeft="56px", paddingRight="56px",
			_tablet={"paddingLeft": "36px", "paddingRight": "36px", "paddingTop": "40px", "paddingBottom": "40px"},
			_mobile={"paddingLeft": "24px", "paddingRight": "24px", "paddingTop": "32px", "paddingBottom": "32px"},
		)  # fmt: skip
	return k.section([on.box("panel", grid, [say, act])])
