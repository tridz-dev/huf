"""Design resolver for generated Builder pages: palette, type pair, density and radius to literal CSS values.

Pure. A page names a preset (or three brand colours) and every section reads its colours, type and
spacing from the resulting ``Design``. All text and background pairs are derived so that they keep a
contrast ratio of at least 4.5:1, whatever colours come in.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from huf.ai.deskai.builder_authoring.style import families

MIN_CONTRAST = 4.5
LIGHT_ACCENT, VISIBLE_FILL = 3.0, 2.6
_AIM = 4.6  # leaves room for rounding to 8-bit channels
BREAKPOINTS = ("desktop", "tablet", "mobile")
HEX = re.compile(r"#[0-9a-fA-F]{6}")
WHITE, BLACK = "#FFFFFF", "#0B0B0B"

# bright: the accent as it appears on the ink tone. band: background of the accent tone when it is not the accent.
PALETTES: dict[str, dict[str, str]] = {
	"ink": {"paper": "#FFFFFF", "ink": "#12141C", "accent": "#2A3FE5", "bright": "#A9B6FF"},
	"forest": {
		"paper": "#F6F9F5",
		"ink": "#0E2A1D",
		"accent": "#1C6B45",
		"bright": "#C2EC6B",
		"band": "#C2EC6B",
	},
	"clay": {"paper": "#F8F6F6", "ink": "#2A1517", "accent": "#9B2C2C", "bright": "#FFB7A1"},
	"ocean": {"paper": "#F5F9FB", "ink": "#082633", "accent": "#03657F", "bright": "#86DDEB"},
	"plum": {
		"paper": "#FBF8FC",
		"ink": "#28112F",
		"accent": "#7D1F70",
		"bright": "#F4B0DF",
		"band": "#F4B0DF",
	},
	"mono": {
		"paper": "#FFFFFF",
		"ink": "#0D0D0D",
		"accent": "#0D0D0D",
		"bright": "#FFFFFF",
		"band": "#E4E4E4",
	},
}
PALETTE_ABOUT = {
	"ink": "white, near-black, cobalt blue; software and services",
	"forest": "pale green-white, deep green, lime highlight; food, nature, community",
	"clay": "cool off-white, oxblood; craft, publishing, hospitality",
	"ocean": "blue-white, deep teal; health, travel, public sector",
	"plum": "lilac-white, aubergine, pink highlight; culture, beauty, events",
	"mono": "black, white and grey only; portfolios, architecture",
}

# width: average glyph width in em, used to fit headings to their column.
TYPES: dict[str, dict[str, Any]] = {
	"editorial": {
		"heading": "Gloock", "body": "Libre Franklin", "label": "Libre Franklin",
		"weight": "400", "strong": "600", "tracking": "-0.015em", "leading": "1.02", "width": 0.5,
	},
	"grotesk": {
		"heading": "Schibsted Grotesk", "body": "Schibsted Grotesk", "label": "Schibsted Grotesk",
		"weight": "700", "strong": "600", "tracking": "-0.035em", "leading": "0.98", "width": 0.53,
	},
	"humanist": {
		"heading": "Bricolage Grotesque", "body": "Figtree", "label": "Figtree",
		"weight": "700", "strong": "600", "tracking": "-0.03em", "leading": "0.98", "width": 0.51,
	},
	"technical": {
		"heading": "Chivo", "body": "Chivo", "label": "Chivo Mono",
		"weight": "600", "strong": "600", "tracking": "-0.035em", "leading": "1.0", "width": 0.54,
	},
}  # fmt: skip
# Faces of the style families, each with the stack that replaces it where web fonts are blocked. Builder escapes every
# space in a font name, so a list has no space after its commas and no quotes.
_SANS = "Helvetica Neue,Arial,sans-serif"
STYLE_TYPES: dict[str, dict[str, Any]] = {
	"product": {
		"heading": f"Inter Tight,Inter,{_SANS}", "body": f"Inter,{_SANS}", "label": f"Inter,{_SANS}",
		"weight": "600", "strong": "600", "tracking": "-0.028em", "leading": "1.04", "width": 0.5,
	},
	"technical_mono": {
		"heading": f"IBM Plex Sans,Inter,{_SANS}", "body": f"IBM Plex Sans,Inter,{_SANS}",
		"label": "IBM Plex Mono,Menlo,Consolas,Liberation Mono,monospace",
		"weight": "600", "strong": "600", "tracking": "-0.025em", "leading": "1.08", "width": 0.53,
	},
	"advisory": {
		"heading": "Source Serif 4,Charter,Georgia,serif", "body": f"Source Sans 3,{_SANS}", "label": f"Source Sans 3,{_SANS}",
		"weight": "600", "strong": "600", "tracking": "-0.018em", "leading": "1.1", "width": 0.5,
	},
	"industrial": {
		"heading": "Archivo Narrow,Arial Narrow,Liberation Sans Narrow,Arial,sans-serif", "body": f"Archivo,{_SANS}",
		"label": f"Archivo,{_SANS}", "weight": "700", "strong": "600", "tracking": "-0.02em", "leading": "1.0", "width": 0.44,
	},
	"corporate": {
		"heading": f"Manrope,Inter,{_SANS}", "body": f"Manrope,Inter,{_SANS}", "label": f"Manrope,Inter,{_SANS}",
		"weight": "700", "strong": "700", "tracking": "-0.028em", "leading": "1.1", "width": 0.54,
	},
}  # fmt: skip
TYPE_ABOUT = {
	"editorial": "Gloock headings with Libre Franklin; reading, culture, hospitality",
	"grotesk": "Schibsted Grotesk throughout; direct and modern",
	"humanist": "Bricolage Grotesque with Figtree; warm and friendly",
	"technical": "Chivo with Chivo Mono labels; tools, engineering, data",
}

# step -> desktop, tablet, mobile in px
SIZES: dict[str, tuple[int, int, int]] = {
	"poster": (128, 92, 56),
	"display": (104, 76, 48),
	"title": (76, 60, 42),
	"heading": (52, 44, 34),
	"subheading": (30, 27, 24),
	"item": (22, 21, 20),
	"lead": (22, 20, 18),
	"body": (17, 17, 16),
	"small": (15, 15, 15),
	"label": (14, 14, 14),
}
_SECTION = {"airy": (112, 88, 68), "balanced": (88, 72, 54), "compact": (64, 54, 44)}
_FACTOR = {"airy": 1.15, "balanced": 1.0, "compact": 0.8}
SPACES: dict[str, tuple[int, int, int]] = {
	"block": (64, 48, 36),
	"gap": (32, 28, 24),
	"row": (28, 26, 22),
	"stack": (24, 22, 20),
	"tight": (12, 12, 10),
}
GUTTER = (48, 32, 20)
CONTENT_WIDTH = 1240
RADII = {"none": "0px", "soft": "6px", "round": "18px"}
CHOICES: dict[str, tuple[str, ...]] = {
	"style": tuple(families.FAMILIES),
	"palette": tuple(PALETTES),
	"type": tuple(TYPES),
	"density": tuple(_SECTION),
	"radius": tuple(RADII),
}
DEFAULTS = {"palette": "ink", "type": "grotesk", "density": "balanced", "radius": "soft"}
TONES = ("paper", "surface", "ink", "accent")


# ------------------------------------------------------------------------------- colour maths
def _rgb(colour: str) -> tuple[int, int, int]:
	return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def luminance(colour: str) -> float:
	channels = [c / 255 for c in _rgb(colour)]
	r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
	return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, two: str) -> float:
	a, b = sorted((luminance(one), luminance(two)), reverse=True)
	return (a + 0.05) / (b + 0.05)


def mix(one: str, two: str, share: float) -> str:
	"""``share`` of ``one`` over ``two``."""
	pairs = zip(_rgb(one), _rgb(two), strict=True)
	return "#" + "".join(f"{round(a * share + b * (1 - share)):02X}" for a, b in pairs)


def legible(colour: str, background: str) -> str:
	"""``colour``, moved towards black or white only as far as it needs to be readable on ``background``."""
	target = max((BLACK, WHITE), key=lambda c: contrast(c, background))
	for step in range(21):
		tried = mix(target, colour, step / 20)
		if contrast(tried, background) >= _AIM:
			return tried
	return target


# ------------------------------------------------------------------------------- the design
class Design:
	"""Resolved design. ``spec`` is the normalized input, safe to store and to resolve again."""

	def __init__(self, spec: dict[str, Any]):
		self.spec = spec
		palette = spec["palette"]
		colours = (
			dict(PALETTES[palette])
			if isinstance(palette, str)
			else {k: v.upper() for k, v in palette.items()}
		)
		self._type = {**TYPES, **STYLE_TYPES}[spec["type"]]
		self.density = spec["density"]
		self.radius = RADII[spec["radius"]]
		self._tones = self._build_tones(colours, styled=bool(spec.get("style")))
		self.sizes = SIZES
		self.section, self.gutter, self.factor = _SECTION[self.density], GUTTER, _FACTOR[self.density]
		self.width = CONTENT_WIDTH
		self.body_leading = "1.6"
		self.button_radius = "999px" if spec["radius"] == "round" else self.radius
		self.heading_style: dict[str, str] = {}  # extra declarations a matched page puts on its headings
		self.item_style: dict[str, str] = {}  # and on its smallest headings
		self.button_style: dict[str, str] = {}
		self.spaces = SPACES
		self.measure_text = ""  # longest line of running text; empty keeps the section's own
		self.family = families.get(spec.get("style"))
		if self.family:
			self._follow(self.family)

	def _follow(self, family: families.Family) -> None:
		"""Take scale, space, shape and measure from a style family. Colours, faces and radius are already chosen."""
		self.sizes, self.spaces = families.sizes(family), families.spaces(family)
		self.section = tuple(round(size * _FACTOR[self.density]) for size in family.section)
		self.width, self.measure_text, self.body_leading = family.width, family.measure, "1.6"
		self.button_style = dict(family.button)
		if self.spec["type"] == family.type:
			self._type = {**self._type, "leading": family.leading}

	@staticmethod
	def _build_tones(colours: dict[str, str], *, styled: bool = False) -> dict[str, dict[str, str]]:
		paper, ink, accent = colours["paper"], colours["ink"], colours["accent"]
		bright = colours.get("bright") or mix(accent, WHITE, 0.45)
		band = colours.get("band") or accent
		backgrounds = {"paper": paper, "surface": mix(ink, paper, 0.055), "ink": ink, "accent": band}
		mark_on_paper = accent
		if styled:
			light = contrast(accent, paper) < LIGHT_ACCENT  # yellow and the like work as a fill, not as text
			mark_on_paper = ink if light else accent
			# the button on ink keeps the brand colour while it stands out there, and turns to paper when it does not
			bright = accent if contrast(accent, ink) >= VISIBLE_FILL else paper
			backgrounds["surface"] = mix(mix(accent, ink, 0.25 if light else 0.6), paper, 0.06)  # neutrals carry the brand hue
		tones = {}
		for name, bg in backgrounds.items():
			fg = legible(max((ink, paper), key=lambda c: contrast(c, bg)), bg)
			light_mark = mix(accent, WHITE, 0.6) if styled else bright
			mark = legible({"ink": light_mark, "accent": fg}.get(name, mark_on_paper), bg)
			button = {"ink": bright, "accent": fg}.get(name, accent)
			tones[name] = {
				"bg": bg,
				"fg": fg,
				"muted": legible(mix(fg, bg, 0.66), bg),
				"line": mix(fg, bg, 0.18),
				"accent": mark,
				"button": button,
				"on_button": legible(max((paper, ink), key=lambda c: contrast(c, button)), button),
			}
		return tones

	def tone(self, name: str = "paper") -> dict[str, str]:
		"""bg, fg, muted, line, plus accent (as text), button and on_button for that background."""
		return dict(self._tones[name])

	def color(self, role: str) -> str:
		paper, accent = self._tones["paper"], self._tones["accent"]
		return {
			"paper": paper["bg"],
			"ink": paper["fg"],
			"muted": paper["muted"],
			"line": paper["line"],
			"accent": paper["accent"],
			"on_accent": legible(accent["fg"], paper["accent"]),
			"surface": self._tones["surface"]["bg"],
		}[role]

	def font(self, role: str = "body") -> str:
		return self._type[role]

	def face(self, role: str = "body") -> str:
		"""The family without its fallback stack. The Builder editor loads a web font only by this name."""
		return self._type[role].split(",")[0]

	@property
	def weight(self) -> str:
		return self._type["weight"]

	@property
	def strong(self) -> str:
		return self._type["strong"]

	@property
	def tracking(self) -> str:
		return self._type["tracking"]

	@property
	def leading(self) -> str:
		return self._type["leading"]

	@property
	def glyph(self) -> float:
		return self._type["width"]

	def size(self, step: str, at: str = "desktop") -> str:
		return f"{self.sizes[step][BREAKPOINTS.index(at)]}px"

	def space(self, step: str, at: str = "desktop") -> str:
		index = BREAKPOINTS.index(at)
		if step == "section":
			return f"{self.section[index]}px"
		if step == "gutter":
			return f"{self.gutter[index]}px"
		return f"{round(self.spaces[step][index] * self.factor / 2) * 2}px"

	def measure(self, text: str) -> float:
		"""Rough width of ``text`` in the heading face, in em."""
		total = 0.0
		for char in text:
			if char in "iIjl.,:;'|!":
				total += 0.27
			elif char in "ftr -()":
				total += 0.37
			elif char in "vycsxzk?":
				total += 0.5
			elif char in "mwMW@%":
				total += 0.86
			else:
				total += 0.66 if char.isupper() else 0.57
		return total * self.glyph / 0.51

	def fit(self, text: str, step: str, width: int = 1240, lines: int = 3) -> tuple[int, int, int]:
		"""Heading sizes for the three breakpoints, stepped down so a long text keeps to ``lines`` and its
		longest word fits a 390px phone."""
		width = round(width * self.width / CONTENT_WIDTH)
		length = max(self.measure(text), 0.3)
		word = max((self.measure(w) for w in text.split()), default=0.3)
		sizes = []
		for index, room in enumerate((width, min(width, 740), 350)):
			allowed = room * (lines + index) * 0.88 / length
			longest = room / (word * 1.04)
			floor = (30, 28, 24)[index]
			fitted = max(floor, min(self.sizes[step][index], allowed))
			sizes.append(int(min(fitted, longest) // 2 * 2))
		return sizes[0], sizes[1], sizes[2]


# ------------------------------------------------------------------------------- input
def catalog() -> dict[str, Any]:
	"""Presets for the authoring guide."""
	return {
		"style": families.about(),
		"palette": PALETTE_ABOUT,
		"custom_palette": {"paper": "#RRGGBB page background", "ink": "#RRGGBB text", "accent": "#RRGGBB"},
		"type": TYPE_ABOUT,
		"density": list(_SECTION),
		"radius": list(RADII),
		"defaults": dict(DEFAULTS),
	}


def _check_palette(value: Any, error: Callable) -> Any:
	if isinstance(value, str):
		if value in PALETTES:
			return value
		error("design.palette", "unknown_palette", f"'{value}' is not a palette.", allowed=list(PALETTES))
		return DEFAULTS["palette"]
	names = ("paper", "ink", "accent")
	if not isinstance(value, dict) or set(value) != set(names):
		error(
			"design.palette",
			"bad_palette",
			"A palette is a preset name or exactly the three colours paper, ink and accent.",
			allowed=list(PALETTES),
		)
		return DEFAULTS["palette"]
	bad = [n for n in names if not (isinstance(value[n], str) and HEX.fullmatch(value[n]))]
	for name in bad:
		error(f"design.palette.{name}", "bad_colour", f"{name} must be a hex colour such as #12141C.")
	if bad:
		return DEFAULTS["palette"]
	ratio = contrast(value["ink"], value["paper"])
	if ratio < MIN_CONTRAST:
		error(
			"design.palette.ink",
			"low_contrast",
			f"ink on paper has a contrast of {ratio:.1f}:1; text needs at least {MIN_CONTRAST}:1.",
			fix="Use a darker ink or a lighter paper.",
		)
		return DEFAULTS["palette"]
	return {n: value[n].upper() for n in names}


def validate_design(raw: Any, error: Callable, default: dict | None = None, *, brand: str = "") -> dict[str, Any]:
	"""Normalized design spec. ``error(path, code, message, fix=None, allowed=None)`` collects problems."""
	spec = {**DEFAULTS, **(default or {})}
	style = raw.get("style") if isinstance(raw, dict) else None
	family = families.get(style)
	if family and spec.get("style") != style:  # a new style brings its whole system, not the site's old parts
		spec = {"style": style, "palette": families.colours(family, brand), **{part: getattr(family, part) for part in ("type", "density", "radius")}}
	family = families.get(spec.get("style"))
	if raw is None:
		return spec
	if not isinstance(raw, dict):
		error("design", "bad_type", "design must be an object.", allowed=list(CHOICES))
		return spec
	for key, value in raw.items():
		if key not in CHOICES:
			error(f"design.{key}", "unknown_field", f"design has no '{key}'.", allowed=list(CHOICES))
		elif key == "palette" and family and isinstance(value, dict) and set(value) < {"paper", "ink", "accent"} and value:
			spec[key] = _check_palette({**families.colours(family), **value}, error)  # a brand colour alone is enough
		elif key == "type" and family and value == family.type:
			spec[key] = value
		elif key == "palette":
			spec[key] = _check_palette(value, error)
		elif value in CHOICES[key]:
			spec[key] = value
		else:
			error(f"design.{key}", "bad_choice", f"'{value}' is not a {key}.", allowed=list(CHOICES[key]))
	return spec


def from_tree(tree: list[dict], tokens: dict[str, str] | None = None) -> Design:
	"""Design read off an existing page, so a new section looks like the rest of it. ``tokens`` may map
	``var(--handle)`` handles to colours; without it they are used as they are and only the maths is skipped."""
	from huf.ai.deskai.builder_authoring.sections._match import read

	return read(tree, tokens or {})


def resolve(spec: dict[str, Any] | None = None) -> Design:
	"""Design for a normalized (or partial, or empty) spec. Raises ValueError on a bad one."""
	problems: list[str] = []
	clean = validate_design(spec, lambda path, code, message, **_: problems.append(f"{path}: {message}"))
	if problems:
		raise ValueError("\n".join(problems))
	return Design(clean)
