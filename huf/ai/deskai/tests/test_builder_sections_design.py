"""Design resolver: legible in every preset and with any brand colours."""

import itertools

import pytest

from huf.ai.deskai.builder_authoring import design

CUSTOM = [
	{"paper": "#FFFFFF", "ink": "#222222", "accent": "#FFE100"},
	{"paper": "#111111", "ink": "#F5F5F5", "accent": "#FF5A1F"},
	{"paper": "#F0F0F0", "ink": "#6B6B6B", "accent": "#808080"},
]


@pytest.mark.parametrize("palette", [*design.PALETTES, *CUSTOM], ids=str)
def test_tone_pairs_are_legible(palette):
	look = design.resolve({"palette": palette})
	for name in design.TONES:
		tone = look.tone(name)
		for role in ("fg", "muted", "accent"):
			assert design.contrast(tone[role], tone["bg"]) >= design.MIN_CONTRAST, (name, role)
		assert design.contrast(tone["on_button"], tone["button"]) >= design.MIN_CONTRAST, name
	assert design.contrast(look.color("on_accent"), look.color("accent")) >= design.MIN_CONTRAST


def test_problems_are_collected_with_choices():
	found = []
	raw = {"palette": "inkk", "type": "x", "colour": 1}
	spec = design.validate_design(
		raw, lambda path, code, message, fix=None, allowed=None: found.append((path, code, bool(allowed)))
	)
	assert found == [
		("design.palette", "unknown_palette", True),
		("design.type", "bad_choice", True),
		("design.colour", "unknown_field", True),
	]
	assert spec == design.DEFAULTS


def test_low_contrast_brand_colours_are_refused():
	with pytest.raises(ValueError, match="contrast"):
		design.resolve({"palette": {"paper": "#FFFFFF", "ink": "#AAAAAA", "accent": "#000000"}})


def test_site_default_is_used_when_a_page_has_no_design():
	site = {"palette": "plum", "type": "technical"}
	spec = design.validate_design(None, pytest.fail, site)
	assert spec["palette"] == "plum" and design.resolve(spec).spec == spec


def test_scales_step_down_and_long_headings_shrink():
	look = design.resolve()
	for step in design.SIZES:
		sizes = [int(look.size(step, at)[:-2]) for at in design.BREAKPOINTS]
		assert sizes == sorted(sizes, reverse=True)
	assert (
		look.fit("Books", "poster")[0]
		> look.fit("A much longer heading about books and shelves " * 3, "poster")[0]
	)
	assert look.fit("Donaudampfschifffahrtsgesellschaft", "display")[2] < 24
	assert int(look.size("display")[:-2]) >= 3.5 * int(look.size("body")[:-2])


def test_density_changes_spacing():
	pads = [design.resolve({"density": d}).space("section") for d in ("airy", "balanced", "compact")]
	assert len(set(pads)) == 3 and all(a != b for a, b in itertools.pairwise(pads))
