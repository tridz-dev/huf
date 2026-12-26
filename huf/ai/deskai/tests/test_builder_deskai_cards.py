"""Builder skill and knowledge cards stay in sync with the authoring registries. Pure python, no bench."""

# ruff: noqa: S101

import re
from pathlib import Path

from huf.ai.deskai.builder_authoring import design, examples, patch, schema
from huf.ai.deskai.builder_authoring.sections import REGISTRY
from huf.ai.deskai.tools import builder_intent
from huf.ai.skills.builtin import builder as builder_skill

CARDS = Path(__file__).resolve().parents[3] / "huf" / "data" / "erpnext_playbook"
MAX_CARD_BYTES = 2560
NAMES = {
	"builder-overview",
	"builder-archetypes",
	"builder-section-catalog",
	"builder-data-binding",
	"builder-design",
	"builder-edit-existing-page",
	"builder-publish-verify",
	"builder-errors-fixes",
}


def _text(card):
	return (CARDS / f"{card}.md").read_text()


def _keys(card, heading):
	section = re.search(rf"^## {heading}\n(.*?)(?=^## |\Z)", _text(card), re.S | re.M)
	assert section, f"{card} has no '## {heading}' section"
	return re.findall(r"^- `([a-z_]+)`", section.group(1), re.M)


def test_cards_exist_fit_the_budget_and_name_real_tools():
	assert {p.stem for p in CARDS.glob("builder-*.md")} == NAMES
	for card in NAMES:
		assert len(_text(card).encode()) <= MAX_CARD_BYTES, card
		named = set(re.findall(r"`(deskai_[a-z_]*builder[a-z_]*)", _text(card)))
		assert named <= set(builder_intent.TOOLS), card


def test_example_names_in_the_cards_exist_and_no_library_example_is_used():
	named = re.findall(r'example="([a-z-]+)"|`(landing-[a-z]+)`', _text("builder-archetypes"))
	assert named and {a or b for a, b in named} <= set(examples.names())
	for card in NAMES:
		assert not re.search(r"\b(books?|librar\w*|loans?)\b", _text(card), re.I), card


def test_section_catalog_lists_exactly_the_registry():
	assert _keys("builder-section-catalog", "Sections") == list(REGISTRY)


def test_archetype_card_lists_exactly_the_archetypes():
	assert _keys("builder-archetypes", "Archetypes") == list(schema.ARCHETYPES)


def test_design_card_names_every_preset():
	text = _text("builder-design")
	for options in design.CHOICES.values():
		for option in options:
			assert f"`{option}`" in text, option


def test_edit_card_names_every_patch_operation():
	named = set(re.findall(r"^   - `([a-z_]+) \{", _text("builder-edit-existing-page"), re.M))
	assert named == set(patch.OPS)


def test_skill_sections_are_all_injected():
	assert list(builder_skill.sections()) == ["routing", "authoring", "design", "editing", "publishing"]
	for body in builder_skill.sections().values():
		assert body and body in builder_intent.GUIDANCE
		assert "## " not in body


def test_skill_is_registered():
	from huf import hooks

	assert "huf_builder" in {row["skill_name"] for row in hooks.huf_skills}
