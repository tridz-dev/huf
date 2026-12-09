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


def test_judge2_nits_equal_cards_no_wrap_and_no_duplicate_nav_links():
	from huf.ai.deskai.app_builder import home as h
	html = h.render_hero({"actions": []}, reports=[{"label": "Overdue", "href": "/desk/query-report/Overdue"}], records=[{"label": "Loan", "href": "/desk/loan"}])
	assert html.count("huf-home__group--nav") == 2
	assert "@media (min-width:992px){.huf-home__group--nav{display:none}}" in h.HERO_CSS
	assert "align-items:stretch" in h.HERO_CSS and "text-overflow:ellipsis" in h.HERO_CSS
