"""Studio knowledge cards stay in sync with the authoring registries. Pure python, no bench."""

# ruff: noqa: S101

import re
from pathlib import Path

from huf.ai.deskai.studio_authoring import archetypes
from huf.ai.deskai.studio_authoring.blocks import REGISTRY

CARDS = Path(__file__).resolve().parents[3] / "huf" / "data" / "erpnext_playbook"
MAX_CARD_BYTES = 2560
STUDIO_CARDS = {
	"studio-overview",
	"studio-archetypes",
	"studio-block-catalog",
	"studio-data-binding",
	"studio-edit-customized-page",
	"studio-publish-verify",
	"studio-permissions-preview",
	"studio-errors-fixes",
	"studio-theme-and-design",
}


def _section_keys(card: str, heading: str) -> list[str]:
	text = (CARDS / f"{card}.md").read_text()
	section = re.search(rf"^## {heading}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
	assert section, f"{card} has no '## {heading}' section"
	return re.findall(r"^- `([a-z_]+)`", section.group(1), re.M)


def _cards():
	return [p for p in sorted(CARDS.glob("*.md")) if p.name != "INDEX.md"]


def test_block_catalog_lists_exactly_the_registry_kinds():
	assert _section_keys("studio-block-catalog", "Blocks") == list(REGISTRY)


def test_archetype_card_lists_exactly_the_archetypes():
	assert _section_keys("studio-archetypes", "Archetypes") == list(archetypes.ARCHETYPES)


def test_studio_cards_exist_and_fit_budget():
	names = {p.stem for p in _cards()}
	assert STUDIO_CARDS <= names
	for card in STUDIO_CARDS | {"frappe-studio"}:
		assert (CARDS / f"{card}.md").stat().st_size <= MAX_CARD_BYTES, card


def test_every_card_has_searchable_card_line_after_front_matter():
	for path in _cards():
		lines = path.read_text().split("\n")
		assert lines[0] == "---", path.name
		end = lines.index("---", 1)
		card_id = next(l.split(":", 1)[1].strip() for l in lines[:end] if l.startswith("card_id:"))
		assert card_id == path.stem
		assert lines[end + 1] == f"Card: {card_id} ({card_id.replace('-', ' ')})", path.name


def test_index_lists_every_card():
	rows = {l.split(" | ")[0] for l in (CARDS / "INDEX.md").read_text().splitlines() if " | " in l}
	rows -= {"card_id", "---"}
	assert rows == {p.stem for p in _cards()}
