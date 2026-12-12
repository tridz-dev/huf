"""Home hero framed action panel."""

# ruff: noqa: S101

from huf.ai.deskai.app_builder.home import HERO_CSS, render_hero

HOME = {
	"primary": {"label": "New loan", "doctype": "Loan", "open": "new"},
	"actions": [{"label": "All loans", "doctype": "Loan", "group": "main"}],
}


def test_title_and_subtitle_escaped():
	html = render_hero({**HOME, "subtitle": "Issue <b>books</b> & more"}, title='Lib "<x>"')
	assert '<h2 class="huf-home__title">Lib &quot;&lt;x&gt;&quot;</h2>' in html
	assert '<p class="huf-home__subtitle">Issue &lt;b&gt;books&lt;/b&gt; &amp; more</p>' in html
	assert "<b>" not in html and "<script" not in html


def test_absent_title_subtitle_has_no_h2_or_p():
	html = render_hero(HOME)
	assert "<h2" not in html and "<p" not in html


def test_panel_wraps_primary_and_peers():
	html = render_hero(HOME, title="Lib")
	panel = html.split('<section class="huf-home__panel">')[1].split("</section>")[0]
	assert "huf-home__primary" in panel and "huf-home__peer" in panel
	assert panel.index("<h2") < panel.index("huf-home__primary")


def test_responsive_grids_in_css():
	assert "repeat(4,minmax(0,1fr))" in HERO_CSS and "min-width:1024px" in HERO_CSS


def test_equal_cards_no_wrap_and_no_duplicate_nav_links():
	from huf.ai.deskai.app_builder import home as h
	html = h.render_hero({"actions": []}, reports=[{"label": "Overdue", "href": "/desk/query-report/Overdue"}], records=[{"label": "Loan", "href": "/desk/loan"}])
	assert html.count("huf-home__group--nav") == 2
	assert "@media (min-width:992px){.huf-home__group--nav{display:none}}" in h.HERO_CSS
	assert "align-items:stretch" in h.HERO_CSS and "text-overflow:ellipsis" in h.HERO_CSS


def test_actions_dedupe_primary_earlier_and_nav_links():
	home = {
		"primary": {"label": "Schedule visit", "doctype": "Visit", "open": "new"},
		"actions": [
			{"label": "Book visit", "doctype": "Visit", "open": "new", "group": "main"},
			{"label": "Review pending claims", "doctype": "Claim", "filters": [["status", "=", "Pending"]], "group": "main"},
			{"label": "Pending claims", "doctype": "Claim", "filters": [["status", "=", "Pending"]], "group": "main"},
			{"label": "Loan list", "doctype": "Loan", "group": "main"},
			{"label": "All visits", "doctype": "Visit", "group": "main"},
		],
	}
	html = render_hero(home, records=[{"label": "Loan", "href": "/desk/loan"}])
	panel = html.split('<section class="huf-home__panel">')[1].split("</section>")[0]
	assert panel.count("huf-home__peer") == 2
	assert "Book visit" not in panel and "Pending claims<" not in panel and "Loan list" not in panel
	assert "Review pending claims" in panel and "All visits" in panel


def test_mobile_caps_peer_buttons():
	assert ".huf-home__peer:nth-child(n+3){display:none}" in HERO_CSS


def test_generated_report_json_matches_report_view_state():
	import json

	from huf.ai.deskai.app_builder import apply

	row = {"name": "Pending", "doctype": "Claim", "columns": ["title", "amount"], "filters": [("status", "=", "Pending")]}
	doc = apply._report(row, "Clerk", "Claims")
	settings = json.loads(doc.json)
	assert settings["fields"][:2] == [["name", "Claim"], ["docstatus", "Claim"]]
	assert settings["order_by"] == "`tabClaim`.`creation` desc"
	assert settings["group_by"] is None and settings["column_widths"] == {}
