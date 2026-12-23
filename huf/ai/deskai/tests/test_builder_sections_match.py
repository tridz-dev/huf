"""A new section takes the look of the page it is put into."""

import copy

import pytest

from huf.ai.deskai.builder_authoring import design
from huf.ai.deskai.builder_authoring.sections import REGISTRY
from huf.ai.deskai.tests.builder_foreign_pages import TOKENS, hard_page, soft_page
from huf.ai.deskai.tests.builder_section_samples import Ctx, cases, compiled, sample, walk


def styles(tree, element):
	return next(b["baseStyles"] for b in walk(tree) if b["element"] == element)


def build(look, kind, variant):
	ctx = Ctx()
	ctx.design = look
	section = REGISTRY[kind].validate(sample(kind, variant), ctx)
	return REGISTRY[kind].compile(section, ctx)


def test_soft_page():
	look = design.from_tree(soft_page())
	assert (look.font("heading"), look.font("body"), look.weight) == ("Young Serif", "Karla", "400")
	assert (look.width, look.gutter, look.section) == (1040, (40, 40, 20), (120, 120, 64))
	assert (
		look.size("display"),
		look.size("display", "mobile"),
		look.size("heading"),
		look.size("body"),
	) == ("72px", "42px", "44px", "18px")
	assert (look.radius, look.button_radius) == ("24px", "40px")
	paper = look.tone("paper")
	assert (paper["bg"], paper["fg"], paper["muted"], paper["button"]) == (
		"#FDF1F4",
		"#1D3B2A",
		"#4A6354",
		"#C2185B",
	)
	assert styles(build(look, "steps", "rail"), "h3")["fontFamily"] == "Young Serif"
	button = styles(build(look, "cta", "split"), "a")
	assert (
		button["paddingLeft"] == "34px"
		and button["borderTopLeftRadius"] == "40px"
		and button["fontWeight"] == "500"
	)


@pytest.mark.parametrize("tokens", [None, TOKENS])
def test_hard_page_keeps_its_tokens(tokens):
	look = design.from_tree(hard_page(), tokens)
	paper = look.tone("paper")
	assert (paper["bg"], paper["fg"], paper["muted"], paper["button"]) == (
		"var(--coal)",
		"var(--bone)",
		"var(--ash)",
		"var(--acid)",
	)
	assert (look.width, look.section[0], look.radius, look.button_radius) == (1400, 56, "0px", "0px")
	heading = styles(build(look, "features", "ledger"), "h2")
	assert (
		heading["textTransform"] == "uppercase"
		and heading["fontWeight"] == "900"
		and heading["fontFamily"] == "Archivo"
	)
	assert look.tone("accent")["bg"] == "var(--acid)" and look.tone("accent")["fg"] == "#000000"


def test_every_section_compiles_with_a_matched_design_and_the_page_is_not_changed():
	for page in (soft_page(), hard_page()):
		before = copy.deepcopy(page)
		look = design.from_tree(page)
		assert page == before
		for kind, variant in cases():
			if kind not in {"collection", "record_header", "record_body", "facts", "not_found"}:
				for block in walk(build(look, kind, variant)):
					for name in ("baseStyles", "tabletStyles", "mobileStyles"):
						assert all(
							isinstance(v, str) and v.count("(") == v.count(")") for v in block[name].values()
						)


def test_a_page_built_here_reads_back_as_itself():
	look = design.resolve({"palette": "ocean", "type": "humanist"})
	tree = [{"blockId": "root", "element": "div", "originalElement": "body", "baseStyles": {"backgroundColor": look.tone()["bg"]}, "children": [
		compiled("page_header", "stacked", look.spec)[0], compiled("features", "ledger", look.spec)[0], compiled("cta", "split", look.spec)[0],
	]}]  # fmt: skip
	again = design.from_tree(tree)
	for role in ("heading", "body"):
		assert again.font(role) == look.font(role)
	assert again.width == look.width and again.gutter == look.gutter and again.section[0] == look.section[0]
	assert (
		again.tone("paper")["bg"] == look.tone("paper")["bg"]
		and again.tone("paper")["button"] == look.tone("paper")["button"]
	)


@pytest.mark.parametrize(
	"tree",
	[
		[],
		[{}],
		[{"element": "div", "children": [{"element": "p"}]}],
		[None],
		[{"children": None, "baseStyles": None}],
	],
)
def test_an_empty_or_odd_page_falls_back(tree):
	look = design.from_tree(tree)
	assert look.tone("paper")["bg"] == "#FFFFFF" and look.width == 1240 and look.size("body")
