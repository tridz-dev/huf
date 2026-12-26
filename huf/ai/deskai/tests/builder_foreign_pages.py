"""Two pages made by hand in the editor, with nothing in common, to match new sections against."""


def _b(name, element, styles=None, children=(), html=None, mobile=None, **kw):
	block = {"blockId": name, "element": element, "baseStyles": styles or {}, "tabletStyles": {}, "mobileStyles": mobile or {}, "children": list(children), **kw}  # fmt: skip
	return {**block, "innerHTML": html} if html else block


def _page(styles, *sections):
	return [{**_b("root", "div", {"display": "flex", "flexDirection": "column", "width": "100%", **styles}, sections), "originalElement": "body"}]  # fmt: skip


def soft_page():
	"""Serif, warm dark green on pale pink, round corners, roomy, shorthand styles."""
	inner = {"maxWidth": "1040px", "margin": "0 auto", "width": "100%"}
	section = {"padding": "120px 40px", "width": "100%"}
	button = {"background": "#C2185B", "color": "#FFF", "borderRadius": "40px", "padding": "18px 34px", "fontWeight": "500", "display": "inline-block"}  # fmt: skip
	h2 = {"fontFamily": "Young Serif", "fontSize": "44px", "lineHeight": "1.2", "color": "#1D3B2A"}
	copy = {"fontSize": "18px", "lineHeight": "1.7", "color": "#4A6354", "maxWidth": "600px"}
	card = {"background": "#FFFFFF", "borderRadius": "24px", "padding": "32px"}
	return _page(
		{"background": "#FDF1F4", "fontFamily": "Karla", "color": "#1D3B2A"},
		_b("top", "section", section, [_b("top-in", "div", inner, [
			_b("h1", "h1", {**h2, "fontSize": "72px", "marginBottom": "24px"}, html="Flowers grown on the hill", mobile={"fontSize": "42px"}),
			_b("lead", "p", {**copy, "marginBottom": "32px"}, html="Cut in the morning and at your door by noon, all year round."),
			_b("go", "a", button, html="Order a bunch", attributes={"href": "/order"}),
		])], mobile={"padding": "64px 20px"}),
		_b("mid", "section", section, [_b("mid-in", "div", inner, [
			_b("h2", "h2", {**h2, "marginBottom": "28px"}, html="This week"),
			_b("card", "div", card, [_b("h3", "h3", {**h2, "fontSize": "24px"}, html="Dahlias"), _b("p", "p", copy, html="Red and apricot, thirty stems.")]),
		])], mobile={"padding": "64px 20px"}),
	)  # fmt: skip


def hard_page():
	"""Heavy uppercase sans on black, square, tight, token colours, longhand styles."""
	section = {"paddingTop": "56px", "paddingBottom": "56px", "paddingLeft": "24px", "paddingRight": "24px", "width": "100%"}  # fmt: skip
	inner = {"maxWidth": "1400px", "marginLeft": "auto", "marginRight": "auto", "width": "100%"}
	head = {"fontWeight": "900", "textTransform": "uppercase", "letterSpacing": "-0.02em", "lineHeight": "0.9", "color": "var(--bone)"}  # fmt: skip
	copy = {"fontSize": "15px", "lineHeight": "1.45", "color": "var(--ash)"}
	button = {"backgroundColor": "var(--acid)", "color": "#000000", "paddingLeft": "20px", "paddingRight": "20px", "paddingTop": "12px", "paddingBottom": "12px", "fontWeight": "800", "textTransform": "uppercase", "fontSize": "14px", "display": "inline-block"}  # fmt: skip
	return _page(
		{"backgroundColor": "var(--coal)", "fontFamily": "Archivo", "color": "var(--bone)"},
		_b("a", "section", section, [_b("a-in", "div", inner, [
			_b("h1", "h1", {**head, "fontSize": "120px", "marginBottom": "20px"}, html="Loud rooms", mobile={"fontSize": "56px"}),
			_b("p1", "p", {**copy, "marginBottom": "20px"}, html="Six nights a week in the old tram depot, doors at nine."),
			_b("go", "a", button, html="Get tickets", attributes={"href": "/tickets"}),
		])]),
		_b("b", "section", {**section, "backgroundColor": "var(--acid)", "color": "#000000"}, [_b("b-in", "div", inner, [
			_b("h2", "h2", {**head, "fontSize": "64px", "color": "#000000"}, html="Friday"),
			_b("p2", "p", {**copy, "color": "#000000"}, html="Four acts on two floors."),
		])]),
	)  # fmt: skip


TOKENS = {"coal": "#0C0C0D", "bone": "#F2F0EA", "ash": "#A8A6A0", "acid": "#D7FF3E"}
