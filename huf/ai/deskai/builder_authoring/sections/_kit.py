"""Building blocks shared by the section compilers: responsive styles, text, buttons and the section shell.

Styles are longhand CSS only: Builder does not keep key order, so a shorthand beside a longhand can flip.
"""

from __future__ import annotations

from html import escape
from typing import Any


class Style:
	"""Desktop styles with tablet (<=1023px) and mobile (<=576px) overrides; ``|`` merges, right side wins."""

	__slots__ = ("base", "mobile", "tablet")

	def __init__(self, base: dict | None = None, tablet: dict | None = None, mobile: dict | None = None):
		self.base, self.tablet, self.mobile = dict(base or {}), dict(tablet or {}), dict(mobile or {})

	def __or__(self, other: Style | None) -> Style:
		if other is None:
			return self
		return Style(self.base | other.base, self.tablet | other.tablet, self.mobile | other.mobile)


def S(_tablet: dict | None = None, _mobile: dict | None = None, **base: Any) -> Style:
	return Style(base, _tablet, _mobile)


def pad(top: str | None = None, side: str | None = None, bottom: str | None = None) -> dict[str, str]:
	out = {}
	if top is not None:
		out |= {"paddingTop": top, "paddingBottom": bottom if bottom is not None else top}
	if side is not None:
		out |= {"paddingLeft": side, "paddingRight": side}
	return out


def rule(side: str, colour: str, width: str = "1px") -> Style:
	return Style({f"border{side}Width": width, f"border{side}Style": "solid", f"border{side}Color": colour})


def corners(radius: str) -> Style:
	names = ("TopLeft", "TopRight", "BottomLeft", "BottomRight")
	return Style({f"border{n}Radius": radius for n in names})


def columns(template: str, tablet: str | None = None, mobile: str = "minmax(0, 1fr)") -> dict[str, dict]:
	parts = {"base": {"display": "grid", "gridTemplateColumns": template}, "tablet": {}, "mobile": {}}
	if tablet:
		parts["tablet"]["gridTemplateColumns"] = tablet
	parts["mobile"]["gridTemplateColumns"] = mobile
	return parts


def fr(*shares: int) -> str:
	"""Columns that may shrink below their content, so nothing pushes the page wider."""
	return " ".join(f"minmax(0, {s}fr)" for s in shares)


TITLED = ("hero", "page_header", "record_header")
GROUPED = ("collection", "pricing")  # kinds that may follow themselves as one list in groups


def opens_page(sec: dict, ctx) -> bool:
	"""True for the section that must carry the h1 because no other section on the page does."""
	page = getattr(ctx, "page", None) or {}
	others = [s for s in page.get("sections") or [] if isinstance(s, dict)]
	if any(s.get("kind") in TITLED for s in others):
		return False
	first = next((s for s in others if s.get("kind") == sec["kind"]), None)
	return bool(first) and first.get("id") == sec["id"]


# default tones that are not paper
BANDS = {
	("cta", "band"): "accent",
	("cta", "split"): "surface",
	("quotes", "single"): "surface",
	("stats", "band"): "ink",
	("integrations", "grid"): "surface",
	("logo_strip", "credentials"): "surface",
	("page_header", "band"): "accent",
	("footer", "columns"): "ink",
	("footer", "wordmark"): "ink",
}


def sections_above(sec: dict, ctx) -> list[dict]:
	page = getattr(ctx, "page", None) or {}
	others = [s for s in page.get("sections") or [] if isinstance(s, dict)]
	at = next((i for i, s in enumerate(others) if s.get("id") == sec["id"]), 0)
	return others[:at]


def default_tone(sec: dict, above: list[dict]) -> str:
	"""The tone a section paints on when none is given. A surface band never sits under another one."""
	tone = "paper"
	for one in [*above, sec]:
		wanted = one.get("tone") or BANDS.get((one.get("kind"), one.get("variant")), "paper")
		tone = "paper" if wanted == tone == "surface" and not one.get("tone") else wanted
	return tone


def tone_above(sec: dict, ctx) -> str:
	above = sections_above(sec, ctx)
	return default_tone(above[-1], above[:-1]) if above else "paper"


def follows_title(sec: dict, ctx) -> bool:
	"""True when this section is the content of the page title right above it, so it needs no space on top."""
	above = (sections_above(sec, ctx) or [{}])[-1]
	if ctx.design.family and above:
		# a list in several groups reads as one list
		again = above.get("kind") == sec["kind"] and sec["kind"] in GROUPED
		return (again or (above.get("kind") in TITLED[1:] and not sec.get("heading"))) and tone_above(sec, ctx) == sec.get("tone", "paper")
	if above.get("kind") == "record_header":
		return True
	return above.get("kind") == "page_header" and above.get("variant") != "band" and not sec.get("heading")


def data_key(source: dict | None, name: str) -> str:
	return ((source or {}).get("keys") or {}).get(name) or name


class Kit:
	"""Everything a section compiler needs, bound to one section, its tone and the page design."""

	def __init__(self, sec: dict, ctx):
		self.sec, self.ctx, self.design = sec, ctx, ctx.design
		self.tone_name = sec.get("tone") or default_tone(sec, sections_above(sec, ctx))
		self.tone = self.design.tone(self.tone_name)
		self.family = self.design.family

	def on(self, tone: str) -> Kit:
		"""The same section painting on another tone (a filled tile, a highlighted column)."""
		return Kit({**self.sec, "tone": tone}, self.ctx)

	# ------------------------------------------------------------------ blocks
	def node(
		self,
		path: str,
		element: str,
		style: Style | None = None,
		children: list | None = None,
		*,
		html: str | None = None,
		attrs: dict | None = None,
		custom: dict | None = None,
		name: str | None = None,
		bind: dict[str, str] | None = None,
		when: str | None = None,
		repeat: str | None = None,
	) -> dict:
		"""One block. ``bind`` maps innerHTML or an attribute name to a page data key."""
		style = style or Style()
		keys: dict[str, Any] = {
			"baseStyles": style.base,
			"tabletStyles": style.tablet,
			"mobileStyles": style.mobile,
		}
		keys["children"] = [c for c in children or [] if c]
		if html is not None:
			keys["innerHTML"] = html
		if attrs:
			keys["attributes"] = attrs
		if custom:
			keys["customAttributes"] = custom
		if name:
			keys["blockName"] = name
		if bind:
			keys["dynamicValues"] = [
				{
					"key": key,
					"type": "key" if prop == "innerHTML" else "attribute",
					"property": prop,
					"comesFrom": "dataScript",
				}
				for prop, key in bind.items()
			]
		if when:
			keys["visibilityCondition"] = {"key": when, "comesFrom": "dataScript"}
		if repeat:
			keys["isRepeaterBlock"] = True
			keys["dataKey"] = {"key": repeat, "comesFrom": "dataScript"}
		return self.ctx.block(f"{self.sec['id']}/{path}", element, **keys)

	def box(
		self, path: str, style: Style | None = None, children: list | None = None, element="div", **kw
	) -> dict:
		return self.node(path, element, style, children, **kw)

	def section(
		self,
		children: list,
		*,
		element: str = "section",
		label: str | None = None,
		style=None,
		when=None,
		inner=None,
	) -> dict:
		"""The full-width band and its centred column."""
		d, sec = self.design, self.sec
		shell = Style(
			{
				"width": "100%", "boxSizing": "border-box", "position": "relative", "display": "flex",
				"flexDirection": "column", "alignItems": "center",
				"backgroundColor": self.tone["bg"], "color": self.tone["fg"],
				"fontFamily": d.font("body"), "fontSize": d.size("body"), "lineHeight": d.body_leading,
				"scrollMarginTop": "24px",
				**pad(d.space("section"), d.space("gutter")),
			},
			pad(d.space("section", "tablet"), d.space("gutter", "tablet")),
			pad(d.space("section", "mobile"), d.space("gutter", "mobile")),
		)  # fmt: skip
		if (self.tone_name == "paper" or self.family) and follows_title(sec, self.ctx):
			shell = shell | Style(*({"paddingTop": "0px"} for _ in range(3)))
		elif self.family and sections_above(sec, self.ctx) and tone_above(sec, self.ctx) == self.tone_name:
			# on the same ground the padding of the section above already separates the two
			share = 0.6 if sections_above(sec, self.ctx)[-1].get("kind") == "nav" else 0.35
			shell = shell | Style(*({"paddingTop": f"{round(size * share)}px"} for size in d.section))
		body = self.box("inner", S(width="100%", maxWidth=f"{d.width}px") | inner, children)
		custom = {"id": sec["id"], "data-section": f"{sec['kind']}:{sec['variant']}"}
		if label:
			custom["aria-label"] = label
		name = f"{sec['kind'].replace('_', ' ').capitalize()}: {sec['variant'].replace('_', ' ')}"
		return self.node("section", element, shell | style, [body], custom=custom, name=name, when=when)

	# ------------------------------------------------------------------ spacing
	def gap(self, step: str, *props: str) -> Style:
		d = self.design
		sizes = [d.space(step, at) for at in ("desktop", "tablet", "mobile")]
		return Style(*({p: size for p in props} for size in sizes))

	def grid(
		self, desktop: str, tablet: str | None = None, mobile: str = "minmax(0, 1fr)", gap: str = "gap"
	) -> Style:
		return Style(**columns(desktop, tablet, mobile)) | self.gap(gap, "rowGap", "columnGap")

	def stack(self, step: str = "stack") -> Style:
		return S(display="flex", flexDirection="column", minWidth="0px") | self.gap(step, "rowGap")

	# ------------------------------------------------------------------ text
	def type(self, step: str, *, muted: bool = False, colour: str | None = None) -> Style:
		d = self.design
		sizes = [{"fontSize": d.size(step, at)} for at in ("desktop", "tablet", "mobile")]
		style = Style(*sizes) | S(
			color=colour or self.tone["muted" if muted else "fg"], fontFamily=d.font("body")
		)
		leading = {"lead": "1.5", "item": "1.3", "small": "1.5", "label": "1.4"}.get(step, d.body_leading)
		style.base["lineHeight"] = leading
		if step == "item":
			style.base |= {"fontWeight": d.strong, "letterSpacing": "-0.01em", **d.item_style}
		if step == "label":
			style.base |= {"fontFamily": d.font("label"), "fontWeight": "500"}
		return style

	def display(self, sizes: tuple[int, int, int], colour: str | None = None) -> Style:
		"""Heading face at explicit sizes; smaller headings get looser leading and tracking."""
		d = self.design
		style = Style(*({"fontSize": f"{s}px"} for s in sizes))
		loose = sizes[0] <= 34
		style.base |= {
			"fontFamily": d.font("heading"), "fontWeight": d.weight, "color": colour or self.tone["fg"],
			"lineHeight": "1.15" if loose else d.leading if sizes[0] >= 60 else "1.06",
			"letterSpacing": "-0.01em" if loose else d.tracking,
			"overflowWrap": "break-word", "textWrap": "balance", **d.heading_style,
		}  # fmt: skip
		return style

	def text(
		self, path: str, value: str | None, step: str = "body", element: str = "p", style=None, **kw
	) -> dict | None:
		if not value:
			return None
		muted, colour = kw.pop("muted", False), kw.pop("colour", None)
		return self.node(
			path, element, self.type(step, muted=muted, colour=colour) | style, html=escape(value), **kw
		)

	def prose(
		self, path: str, value: str | None, step: str = "body", measure: str = "62ch", **kw
	) -> dict | None:
		"""Supporting copy: muted, held to a readable measure."""
		if self.family and measure == "62ch":
			measure = self.family.measure
		style = S(maxWidth=measure, textWrap="pretty") | kw.pop("style", None)
		return self.text(path, value, step, style=style, muted=kw.pop("muted", True), **kw)

	def heading(
		self,
		path: str,
		value: str | None,
		step: str = "heading",
		element: str = "h2",
		*,
		width=1240,
		lines=3,
		style=None,
		**kw,
	) -> dict | None:
		if not value:
			return None
		colour = kw.pop("colour", None)
		look = self.display(self.design.fit(value, step, width, lines), colour)
		return self.node(path, element, look | style, html=escape(value), **kw)

	# ------------------------------------------------------------------ links
	def focus(self, colour: str | None = None) -> Style:
		return Style(
			{
				"focus-visible:outlineStyle": "solid",
				"focus-visible:outlineWidth": "3px",
				"focus-visible:outlineColor": colour or self.tone["accent"],
				"focus-visible:outlineOffset": "3px",
			}
		)

	def button(self, path: str, link: dict | None, style: Style | None = None) -> dict | None:
		if not link:
			return None
		d, t = self.design, self.tone
		look = (
			S(
				display="inline-flex", alignItems="center", justifyContent="center", minHeight="52px",
				boxSizing="border-box", backgroundColor=t["button"], color=t["on_button"], fontFamily=d.font("body"),
				fontWeight=d.strong, fontSize="17px", lineHeight="1.2", textAlign="center", textDecorationLine="none",
				transitionProperty="background-color, color", transitionDuration="160ms",
				**pad("12px", "26px"),
			)
			| corners(d.button_radius)
			| Style(d.button_style)
			| Style({"hover:backgroundColor": t["fg"], "hover:color": t["bg"]})
			| self.focus()
		)  # fmt: skip
		return self.node(path, "a", look | style, html=escape(link["label"]), attrs={"href": link["href"]})

	def quiet(
		self, path: str, link: dict | None, style: Style | None = None, step: str = "body"
	) -> dict | None:
		"""Secondary action: an underlined link with a full-size target."""
		if not link:
			return None
		look = (
			self.type(step)
			| S(
				display="inline-flex", alignItems="center", minHeight="44px", fontWeight=self.design.strong,
				textDecorationLine="underline", textDecorationThickness="1px", textUnderlineOffset="5px",
				textDecorationColor=self.tone["muted"], transitionProperty="color", transitionDuration="160ms",
			)
			| Style({"hover:color": self.tone["accent"], "hover:textDecorationThickness": "2px"})
			| self.focus()
		)  # fmt: skip
		return self.node(path, "a", look | style, html=escape(link["label"]), attrs={"href": link["href"]})

	def actions(self, path: str, links: list | None, style: Style | None = None) -> dict | None:
		"""First link is the primary button, the rest are quiet."""
		if not links:
			return None
		row = S(display="flex", flexWrap="wrap", alignItems="center", rowGap="12px", columnGap="28px")
		if self.family:  # named here without its fallbacks, so that the Builder editor loads this weight too
			row = row | S(fontFamily=self.design.face("body"), fontWeight=self.design.strong)
		made = [self.button(f"{path}/0", links[0])]
		made += [self.quiet(f"{path}/{i}", link) for i, link in enumerate(links[1:], 1)]
		return self.box(path, row | style, made)

	# ------------------------------------------------------------------ records
	def key(self, name: str) -> str:
		"""Page data key of a list; a page with several lists gives each its own."""
		return data_key(self.ctx.source, name)

	def count(self, sec: dict, style: Style | None = None) -> dict | None:
		"""How many records there are, written out by the page data script."""
		if not sec.get("count_label"):
			return None
		key = self.key("count_text")
		look = self.type("small") | S(fontWeight=self.design.strong) | style
		return self.node("count", "p", look, html="", bind={"innerHTML": key}, when=key)

	# ------------------------------------------------------------------ media
	def picture(
		self, path: str, image: dict | None, ratio: str, style: Style | None = None, **kw
	) -> dict | None:
		if not image and not kw.get("bind"):
			return None
		look = S(width="100%", aspectRatio=ratio, objectFit="cover", display="block") | corners(
			self.design.radius
		)
		image = image or {"src": "", "alt": ""}
		attrs = {"src": image["src"], "alt": image["alt"], "loading": kw.pop("loading", "lazy")}
		return self.node(path, "img", look | style, attrs=attrs, **kw)

	# ------------------------------------------------------------------ common compositions
	def intro(
		self, sec: dict, *, stacked: bool = False, element: str = "h2", step: str = "heading"
	) -> dict | None:
		"""Section heading with its lead: beside each other on desktop, stacked in a narrow column."""
		title, lead = sec.get("heading"), sec.get("lead")
		if not title:
			return None
		if self.family:
			# support stays next to its heading; the larger gap goes to the content below
			head = self.heading("heading", title, step, element, width=400 if stacked else 820, lines=4 if stacked else 3)
			wrap = self.stack() if stacked else self.stack() | S(maxWidth="820px") | self.gap("block", "paddingBottom")
			return self.box("intro", wrap, [head, self.prose("lead", lead, "body" if stacked else "lead")])
		if stacked or not lead:
			head = self.heading(
				"heading", title, step, element, width=440 if stacked else 860, lines=4 if stacked else 3
			)
			wrap = (
				self.stack()
				if stacked
				else self.stack() | S(maxWidth="860px") | self.gap("block", "paddingBottom")
			)
			return self.box("intro", wrap, [head, self.prose("lead", lead)])
		wrap = self.grid(fr(7, 4), fr(1)) | S(justifyContent="space-between", alignItems="end")
		return self.box(
			"intro",
			wrap | self.gap("block", "paddingBottom"),
			[
				self.heading("heading", title, step, element, width=760),
				self.prose("lead", lead, style=S(justifySelf="end", _tablet={"justifySelf": "start"})),
			],
		)

	def aside(self, sec: dict, content: dict, *, extra: list | None = None) -> dict:
		"""Heading held in a sticky left column, content on the right."""
		if not sec.get("heading"):
			return content
		left = self.box("aside", S(position="sticky", top="40px", alignSelf="start", _tablet={"position": "static"}), [
			self.intro(sec, stacked=True), *(extra or []),
		])  # fmt: skip
		return self.box(
			"split",
			self.grid(fr(4, 8) if self.family else fr(5, 7), fr(1))
			| S(_tablet={"rowGap": "40px"}, _mobile={"rowGap": "32px"}),
			[left, content],
		)
