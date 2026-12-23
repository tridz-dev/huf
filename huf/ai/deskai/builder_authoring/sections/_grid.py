"""Grids whose last row is always full: leftover cells share it instead of leaving a hole."""

from __future__ import annotations

from math import lcm

from ._kit import Kit, S, Style


def close(px: int, **style) -> Style:
	"""A column whose lines belong together at every width."""
	gap = {"rowGap": f"{px}px"}
	return S(gap, gap, display="flex", flexDirection="column", minWidth="0px", **gap, **style)


def _spans(count: int, columns: int) -> tuple[int, list[int]]:
	columns = min(columns, count)
	rest = count % columns
	units = lcm(columns, rest) if rest else columns
	return units, [units // columns] * (count - rest) + [units // rest] * rest if rest else [1] * count


def columns_for(count: int, most: int = 4) -> int:
	"""How many columns suit this many cells: an even division when there is one, else the widest that leaves two or more."""
	options = [n for n in range(most, 1, -1) if count % n == 0]
	if options:
		return options[0]
	return next((n for n in range(most, 1, -1) if count % n >= 2), min(most, max(count, 1)))


def filled(k: Kit, count: int, desktop: int, tablet: int = 2, phone: int = 1, gap: str = "gap") -> tuple[Style, list[Style]]:
	"""(grid, one style per cell)."""
	made = [_spans(count, n) for n in (desktop, tablet, phone)]
	parts = [{"gridTemplateColumns": f"repeat({units}, minmax(0, 1fr))"} for units, _ in made]
	parts[0]["display"] = "grid"
	cells = [Style(*({"gridColumnEnd": f"span {spans[i]}"} for _, spans in made)) for i in range(count)]
	return Style(*parts) | k.gap(gap, "rowGap", "columnGap"), [S(minWidth="0px") | cell for cell in cells]
