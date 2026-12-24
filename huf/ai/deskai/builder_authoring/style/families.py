"""Five style families as data. A family is a whole system, so its parts are never mixed by hand.

Type sizes are set per device. ``MAX_JUMP`` keeps the text that supports a heading within reach of it.
"""

from __future__ import annotations

import re
import zlib
from typing import Any, NamedTuple

MAX_JUMP = 4.0  # largest heading size over the size of the text that supports it
Sizes = tuple[int, int, int]  # desktop, tablet, phone


class Family(NamedTuple):
	about: str  # who it is for; shown in the guide
	why: str  # why these faces work together
	never: str  # what it does not do
	words: str  # tone words that lead here when no style is named
	paper: str
	ink: str
	accents: tuple[str, ...]  # one is chosen by the brand name when no brand colour is given
	type: str
	density: str
	radius: str
	h1: Sizes
	h2: Sizes
	h3: Sizes
	body: Sizes
	section: Sizes  # padding above and below a section at balanced density
	inside: Sizes  # gap in a group, between groups, between a heading and its content (desktop)
	width: int  # content column
	measure: str  # longest line of running text
	leading: str
	opening: str  # tone of the hero or page header
	grounds: tuple[str, ...]  # tones the content sections cycle through
	loud: str | None  # section kind that may stand on ink in the middle of the page
	panel: str  # how a box looks: rule | fill | card | frame
	heroes: tuple[str, ...]  # hero variants it allows, best first
	image: str  # picture ratio in a hero
	button: dict[str, str]
	prefer: dict[str, str]  # section kind -> variant that suits it


FAMILIES: dict[str, Family] = {
	"product": Family(
		about="SaaS and apps",
		why="Inter Tight sets a promise in few lines; Inter is its text cut and stays clear in tables and labels.",
		never="shadows outside a product picture, more than one bright hue, decorative icons",
		words=r"saas|product|app\b|modern|friendly|startup|platform|simple|fresh",
		paper="#FFFFFF", ink="#11131A", accents=("#2F4BE0", "#0B7A62", "#0F6CBD", "#5146C7"),
		type="product", density="balanced", radius="soft",
		h1=(66, 54, 40), h2=(40, 36, 30), h3=(22, 21, 20), body=(17, 17, 16),
		section=(96, 76, 56), inside=(10, 24, 48), width=1160, measure="60ch", leading="1.04",
		opening="surface", grounds=("paper", "surface"), loud="stats", panel="card",
		heroes=("split", "type_led"), image="4 / 3",
		button={"fontWeight": "600", "fontSize": "16px", "minHeight": "50px", "paddingLeft": "24px", "paddingRight": "24px"},
		prefer={"features": "bento", "cta": "split", "steps": "rail", "pricing": "columns", "stats": "figures"},
	),
	"technical": Family(
		about="developer tools, security, data",
		why="IBM Plex Sans is drawn for screens and code; Plex Mono marks labels, so facts look measured.",
		never="soft cards, large pictures without data, claims without a figure or a condition",
		words=r"technical|precise|exact|developer|engineer|security|data|infrastructure|factual|scientific|rigorous",
		paper="#FFFFFF", ink="#0D1218", accents=("#0B6BCB", "#0A7A5A", "#4F5BD5", "#0E7490"),
		type="technical_mono", density="balanced", radius="soft",
		h1=(60, 50, 38), h2=(36, 32, 28), h3=(20, 20, 19), body=(17, 17, 16),
		section=(84, 68, 54), inside=(8, 24, 44), width=1160, measure="64ch", leading="1.08",
		opening="ink", grounds=("paper", "surface"), loud=None, panel="frame",
		heroes=("split", "type_led"), image="4 / 3",
		button={"fontWeight": "600", "fontSize": "16px", "minHeight": "48px", "paddingLeft": "22px", "paddingRight": "22px"},
		prefer={"features": "ledger", "cta": "split", "steps": "rail", "pricing": "columns", "stats": "ledger"},
	),
	"advisory": Family(
		about="law, finance, audit, consulting, premium",
		why="Source Serif 4 brings the authority of print to headings; Source Sans 3 shares its proportions and steps back.",
		never="filled boxes, shadows, round corners, a second accent",
		words=r"advis|law|legal|financ|audit|consult|premium|luxur|quiet|calm|elegan|refined|discreet|timeless|senior|trust",
		paper="#FBFBF9", ink="#14202E", accents=("#1F4E79", "#7A2E2E", "#2E5A45", "#6B4E16"),
		type="advisory", density="balanced", radius="none",
		h1=(62, 52, 40), h2=(38, 34, 29), h3=(22, 22, 20), body=(18, 18, 17),
		section=(100, 80, 60), inside=(10, 28, 52), width=1120, measure="62ch", leading="1.1",
		opening="paper", grounds=("paper", "surface", "paper"), loud=None, panel="rule",
		heroes=("split", "type_led", "full_bleed"), image="4 / 5",
		button={"fontWeight": "600", "fontSize": "17px", "minHeight": "52px", "paddingLeft": "28px", "paddingRight": "28px"},
		prefer={"features": "index", "cta": "split", "steps": "rail", "pricing": "ledger", "stats": "ledger"},
	),
	"industrial": Family(
		about="supply, logistics, trades, rates",
		why="Archivo Narrow fits a promise and a price on one line; Archivo is the same design at normal width.",
		never="thin type, long intros, soft shadows, pale buttons",
		words=r"industr|logistic|supply|freight|trade|repair|bold|direct|commercial|strong|no.nonsense|competitive|fast|robust",
		paper="#FFFFFF", ink="#11252D", accents=("#FFC021", "#FF8A1F", "#C9E265", "#FFB000"),
		type="industrial", density="balanced", radius="soft",
		h1=(72, 58, 44), h2=(42, 38, 32), h3=(22, 21, 20), body=(17, 17, 16),
		section=(84, 68, 52), inside=(8, 24, 40), width=1160, measure="60ch", leading="1.0",
		opening="ink", grounds=("paper", "surface"), loud=None, panel="fill",
		heroes=("split", "full_bleed", "type_led"), image="4 / 3",
		button={"fontWeight": "700", "fontSize": "17px", "minHeight": "54px", "paddingLeft": "28px", "paddingRight": "28px"},
		prefer={"features": "ledger", "cta": "band", "steps": "rail", "pricing": "ledger", "stats": "figures"},
	),
	"corporate": Family(
		about="groups, multi-service firms, health, education",
		why="Manrope in two weights: open and even, neither a start-up nor a bank, and easy in many languages.",
		never="hairline grids, sharp corners, loud colour bands, more than one highlight per section",
		words=r"corporate|group|enterprise|institution|human|warm|health|care|education|public|local|neutral|clear|welcom",
		paper="#FFFFFF", ink="#13232B", accents=("#0C6470", "#2451B2", "#8A2F5B", "#3C6A2A"),
		type="corporate", density="balanced", radius="soft",
		h1=(58, 48, 37), h2=(36, 33, 28), h3=(21, 20, 19), body=(17, 17, 16),
		section=(92, 74, 56), inside=(10, 26, 46), width=1160, measure="62ch", leading="1.1",
		opening="surface", grounds=("paper", "surface"), loud="stats", panel="card",
		heroes=("split", "type_led", "full_bleed"), image="4 / 3",
		button={"fontWeight": "700", "fontSize": "16px", "minHeight": "50px", "paddingLeft": "26px", "paddingRight": "26px"},
		prefer={"features": "bento", "cta": "split", "steps": "rail", "pricing": "columns", "stats": "figures"},
	),
}  # fmt: skip


def get(name: Any) -> Family | None:
	return FAMILIES.get(name) if isinstance(name, str) else None


def about() -> dict[str, str]:
	return {name: family.about for name, family in FAMILIES.items()}


def suggest(tone: str) -> str | None:
	"""The family whose words a description uses most, or None."""
	hits = {name: len(re.findall(rf"\b(?:{f.words})", tone or "", re.I)) for name, f in FAMILIES.items()}
	best = max(hits, key=lambda name: hits[name])
	return best if hits[best] else None


def colours(family: Family, brand: str = "") -> dict[str, str]:
	"""Paper, ink and an accent. Two brands get different accents, one brand always the same."""
	pick = zlib.crc32(brand.strip().lower().encode()) % len(family.accents) if brand.strip() else 0
	return {"paper": family.paper, "ink": family.ink, "accent": family.accents[pick]}


def sizes(family: Family) -> dict[str, Sizes]:
	"""Type sizes per step. Seven sizes on a page, no more."""
	inner = tuple(round(size * 0.82) for size in family.h1)
	small = tuple(max(15, size - 2) for size in family.body)
	return {
		"poster": family.h1, "display": family.h1, "title": inner, "heading": family.h2, "subheading": (28, 26, 23),
		"item": family.h3, "lead": (20, 19, 18), "body": family.body, "small": small, "label": (13, 13, 13),
	}  # fmt: skip


def spaces(family: Family) -> dict[str, Sizes]:
	"""Gaps by meaning. Each level is at least one and a half times the one inside it, so groups read as groups."""
	near, apart, block = family.inside
	middle = round((near + apart) / 2)
	return {
		"tight": (near, near, max(near - 2, 6)),
		"stack": (middle, middle, max(14, middle - 2)),
		"gap": (apart, apart - 2, apart - 4),
		"row": (max(18, apart - 4), max(18, apart - 6), 16),
		"block": (block, round(block * 0.85), round(block * 0.7)),
	}
