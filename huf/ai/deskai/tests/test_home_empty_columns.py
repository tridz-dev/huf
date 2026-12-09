from huf.ai.deskai.app_builder import home


def test_hero_script_omits_all_empty_optional_columns():
	script = home.HERO_SCRIPT
	assert "var showDate = !!cfg.date && rows.some(" in script
	assert "var showStatus = !!cfg.status && rows.some(" in script
	assert "if (showDate) { cols.appendChild(" in script
	assert "if (showStatus) { cols.appendChild(" in script
	assert "if (showDate) {\n\t\t\t\tvar stamp" in script
	assert "if (showStatus && row[cfg.status])" in script
	assert "huf-list--nodate" in script and "huf-list--nostatus" in script
	# title column is unconditional
	assert 'cols.appendChild(el("span", "", cfg.title_label));' in script


def test_empty_column_css_only_on_wide_screens():
	assert "@media (min-width:481px){.huf-list--nodate" in home.HERO_CSS
