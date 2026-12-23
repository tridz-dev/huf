"""What a drawn product screen shows: one function per view, ``(kit, path, spec, size) -> block``."""

from __future__ import annotations

import re
from html import escape
from itertools import pairwise

from ._icons import icon
from ._kit import Kit, S, Style, corners
from ._screen import CUT, HIDE, NARROW, around, blend, border, column, face, readable, row, write

GOOD = r"paid|done|delivered|on time|approved|active|live|ready|completed?|healthy|ok|open|signed|passed|confirmed|resolved|in stock|sent|won|synced|up|matched|20[01]"
WARN = r"late|delay(ed)?|at risk|pending|waiting|due|low|draft|review|in review|needs|running late|warning|on hold|paused|expiring|partial"
BAD = r"failed|overdue|blocked|cancell?ed|rejected|error|down|declined|out of stock|missed|500|404"
MOODS = tuple((mood, re.compile(rf"^(?:{words})\b", re.I)) for mood, words in (("good", GOOD), ("warn", WARN), ("bad", BAD)))
HUES = {"good": "#17915A", "warn": "#C77A0A", "bad": "#CC3B38"}
STACKED = {"flexDirection": "column"}


def status(value: str | None) -> str | None:
	return next((mood for mood, words in MOODS if words.match(value or "")), None)


def tag(k: Kit, path: str, value: str, style: Style | None = None) -> dict:
	"""A state as a dot and its word: the colour never carries the meaning alone."""
	hue = HUES.get(status(value) or "", k.tone["muted"])
	return k.box(path, row("7px", maxWidth="100%") | style, [
		k.box(f"{path}/dot", S(width="7px", height="7px", flexShrink="0", backgroundColor=hue) | corners("99px")),
		write(k, f"{path}/word", value, 12, weight="600", style=S(**CUT)),
	])  # fmt: skip


def _pads(size: str, x: int = 20, y: int = 20) -> Style:
	return Style(around(18, 18) if size == "tile" else around(y, x), None, around(16, 16))


# ------------------------------------------------------------------------------- dashboard
def dashboard(k: Kit, path: str, spec: dict, size: str) -> dict:
	parts = [_figures(k, path, spec["figures"], size) if spec.get("figures") else None]
	chart = _chart(k, path, spec["chart"], size) if spec.get("chart") else None
	table = _rows(k, path, spec, size, inset=True) if spec.get("rows") else None
	if chart and table:
		beside = size == "full"
		if beside:
			for part, share in ((chart, "3"), (table, "2")):
				part["baseStyles"] |= {"flexGrow": share, "flexBasis": "0px"}
				part["mobileStyles"] |= {"flexBasis": "auto"}
		look = S(display="flex", columnGap="12px", rowGap="12px", flexDirection="row" if beside else "column", _mobile=STACKED)
		parts.append(k.box(f"{path}/lower", look, [chart, table]))
	else:
		parts += [chart, table]
	return k.box(path, column("12px", flexGrow="1", justifyContent="flex-end") | _pads(size), parts, name="Dashboard")


def _figures(k: Kit, path: str, figures: list[dict], size: str) -> dict:
	cards = []
	for i, item in enumerate(figures):
		at = f"{path}/figure/{i}"
		look = column("3px", flexGrow="1", flexBasis="0px", boxSizing="border-box")
		if size != "tile":
			look = look | S(**around(14, 16)) | corners("10px") | border(k)
		number = S(letterSpacing="-0.02em", lineHeight="1.2", whiteSpace="nowrap", fontVariantNumeric="tabular-nums")
		cards.append(k.box(at, look | (HIDE if i > 1 else S()), [
			write(k, f"{at}/label", item["label"], 12, weight="500", muted=True, style=S(**CUT)),
			write(k, f"{at}/value", item["value"], 26 if size == "full" else 22, weight="600", style=number),
			write(k, f"{at}/note", item.get("note"), 12, muted=True, style=S(**CUT)),
		], name=item["label"]))  # fmt: skip
	return k.box(f"{path}/figures", S(display="flex", columnGap="12px"), cards, name="Figures")


def _levels(k: Kit, height: int) -> Style:
	"""Faint lines behind a chart."""
	return S(
		backgroundImage=f"linear-gradient(to bottom, {k.tone['line']} 1px, rgba(0,0,0,0) 1px)", backgroundSize=f"100% {round(height / 4)}px",
		height=f"{height}px",
	) | border(k, "Bottom")  # fmt: skip


def _chart(k: Kit, path: str, chart: dict, size: str) -> dict:
	values = chart["values"]
	high = {"full": 178, "half": 150, "tile": 160}[size]
	top = max((v["value"] for v in values), default=0) or 1
	line = chart.get("style") == "line" or (len(values) > 9 and not chart.get("style"))
	near = {"columnGap": "6px"}
	if line:
		plot = _line(k, path, values, top, high)
	else:
		peak = max(range(len(values)), key=lambda i: values[i]["value"])
		pale = blend(k.tone["fill"], k.tone["bg"], 0.26)
		bars = [
			k.box(f"{path}/bar/{i}", S(
				height=f"{max(3, round(item['value'] / top * high))}px", flexGrow="1", flexBasis="0px", maxWidth="54px",
				backgroundColor=k.tone["fill"] if i == peak else pale, borderTopLeftRadius="4px", borderTopRightRadius="4px",
			), name=f"Bar {item['label']}")
			for i, item in enumerate(values)
		]  # fmt: skip
		look = S(display="flex", alignItems="flex-end", justifyContent="space-between", columnGap="10px", _mobile=near)
		plot = k.box(f"{path}/bars", look | _levels(k, high + 12), bars, name="Bars")
	step = 1 if len(values) <= 7 else 2
	place = S(flexGrow="1", flexBasis="0px", textAlign="center", whiteSpace="nowrap") | (S() if line else S(maxWidth="54px"))
	labels = [write(k, f"{path}/axis/{i}", item["label"] if i % step == 0 else "\u00a0", 11, muted=True, style=place) for i, item in enumerate(values)]
	axis = k.box(f"{path}/axis", S(display="flex", justifyContent="space-between", columnGap="0px" if line else "10px", paddingTop="8px", _mobile=near), labels)
	title = write(k, f"{path}/chart/title", chart.get("title"), 13, weight="600", style=S(paddingBottom="16px"))
	look = column("0px", boxSizing="border-box")
	if size != "tile":
		look = look | border(k) | corners("10px") | S(**around(14, 16))
	return k.box(f"{path}/chart", look, [title, k.box(f"{path}/plot", S(marginTop="auto"), [plot, axis])], name="Chart")


def _line(k: Kit, path: str, values: list[dict], top: float, high: int) -> dict:
	wide, floor = 600, high + 12
	step = wide / len(values)
	points = [(round(step * (i + 0.5), 1), round(floor - 4 - v["value"] / top * high, 1)) for i, v in enumerate(values)]
	drawn = f"M{points[0][0]} {points[0][1]}"
	for (x0, y0), (x1, y1) in pairwise(points):
		middle = round((x0 + x1) / 2, 1)
		drawn += f" C{middle} {y0} {middle} {y1} {x1} {y1}"
	html = (
		f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {floor}" width="100%" height="100%" preserveAspectRatio="none" aria-hidden="true">'
		f'<path d="{drawn} L{points[-1][0]} {floor} L{points[0][0]} {floor} Z" fill="currentColor" opacity="0.12"/>'
		f'<path d="{drawn}" fill="none" stroke="currentColor" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg>'
	)
	return k.node(f"{path}/line", "div", S(color=k.tone["fill"]) | _levels(k, floor), html=html, name="Line")


# ------------------------------------------------------------------------------- table
def _rows(k: Kit, path: str, spec: dict, size: str, *, inset: bool = False) -> dict:
	rows, heads = spec["rows"], spec.get("columns")
	wide = len(rows[0])
	shown = 2 if size == "tile" or inset else 4 if size == "half" else wide
	side = 0 if size == "tile" else 16 if inset else 20
	# figures line up on the right, words on the left
	final_number = all(re.search(r"\d", cells[-1]) and not status(cells[-1]) for cells in rows)

	def line(at: str, cells: list[str], head: bool, last: bool) -> dict:
		made = []
		for j, cell in enumerate(cells):
			final = j == wide - 1 and wide > 1
			if not final and j >= max(1, shown - 1):
				continue
			look = S(flexGrow="2" if j == 0 else "1", flexBasis="0px", fontVariantNumeric="tabular-nums")
			if final and (final_number or inset or size == "tile"):
				look = look | S(textAlign="right", justifyContent="flex-end", flexGrow="1")
			if j and not final:
				look = look | HIDE  # a phone keeps the first and the last column
			if final and not head and status(cell):
				made.append(tag(k, f"{at}/{j}", cell, look))
			else:
				weight = "500" if head else "600" if j == 0 or (final and final_number) else "400"
				made.append(write(k, f"{at}/{j}", cell, 12 if head else 13, weight=weight, muted=head or 0 < j < wide - 1, style=S(**CUT) | look))
		look = row("16px", **around(8 if head else 11, side), boxSizing="border-box", _mobile={**around(8 if head else 11, min(side, 16)), "columnGap": "10px"})
		if head and size != "tile":
			look = look | S(backgroundColor=k.tone["quiet"])
		return k.box(at, look | (S() if last else border(k, "Bottom")), made, name="Column names" if head else cells[0])

	made = [line(f"{path}/head", heads, True, False)] if heads and size != "tile" else []
	made += [line(f"{path}/row/{i}", cells, False, i == len(rows) - 1) for i, cells in enumerate(rows)]
	look = column("0px")
	if inset and size != "tile":
		look = look | border(k) | corners("10px") | S(overflowX="hidden", overflowY="hidden")
	return k.box(f"{path}/table", look, made, name="Table")


def table(k: Kit, path: str, spec: dict, size: str) -> dict:
	look = column("0px", flexGrow="1") | (_pads(size) if size == "tile" else S(paddingBottom="8px"))
	return k.box(path, look, [_rows(k, path, spec, size)], name="List")


# ------------------------------------------------------------------------------- board
def board(k: Kit, path: str, spec: dict, size: str) -> dict:
	made = []
	for i, group in enumerate(spec["board"][: {"full": 4, "half": 3, "tile": 2}[size]]):
		cards = []
		for j, card in enumerate(group["cards"]):
			at = f"{path}/{i}/{j}"
			foot = [write(k, f"{at}/note", card.get("note"), 12, muted=True, style=S(**CUT)), face(k, f"{at}/who", card["who"], 24) if card.get("who") else None]
			look = column("8px", **around(12, 12), backgroundColor=k.tone["bg"]) | corners("9px") | border(k)
			cards.append(k.box(at, look, [
				tag(k, f"{at}/tag", card["tag"]) if card.get("tag") else None,
				write(k, f"{at}/title", card["title"], 13, weight="600"),
				k.box(f"{at}/foot", row("8px", justifyContent="space-between"), foot) if any(foot) else None,
			], name="Card"))  # fmt: skip
		head = k.box(f"{path}/{i}/head", row("8px", paddingBottom="2px"), [
			write(k, f"{path}/{i}/title", group["title"], 12, weight="600", style=S(**CUT)),
			write(k, f"{path}/{i}/count", len(group["cards"]), 12, muted=True),
		])  # fmt: skip
		made.append(k.box(f"{path}/{i}", column("8px", flexGrow="1", flexBasis="0px") | (S() if i < 2 else HIDE), [head, *cards], name=group["title"]))
	look = S(display="flex", columnGap="14px", alignItems="flex-start", backgroundColor=k.tone["quiet"], flexGrow="1")
	return k.box(path, look | _pads(size, 18, 18), made, name="Board")


# ------------------------------------------------------------------------------- day plan
def _minutes(value: str) -> int:
	return int(value[:2]) * 60 + int(value[3:])


def lanes(k: Kit, path: str, spec: dict, size: str) -> dict:
	"""People or places down the side, the clock across the top, work as blocks drawn to the minute."""
	shown = spec["lanes"][: 3 if size == "tile" else 5]
	times = [_minutes(item[end]) for lane in shown for item in lane["items"] for end in ("from", "to")]
	low, high = min(times) // 60 * 60, -(-max(times) // 60) * 60
	hours = (high - low) // 60
	step = next((n for n in (1, 2, 3, 4) if hours / n <= (8 if size == "full" else 5)), 6)
	corner = S(width={"full": "150px", "half": "104px", "tile": "76px"}[size], flexShrink="0", _mobile={"width": "76px"})
	edge = S(display="flex", paddingLeft="20px", paddingRight="12px", _mobile={"paddingLeft": "14px"})

	def share(minutes: int) -> str:
		return f"{round(minutes / (hours * 60) * 100, 2)}%"

	marks = []
	for i in range(-(-hours // step)):
		look = S(position="absolute", left=share(i * step * 60), top="10px")
		marks.append(write(k, f"{path}/hour/{i}", f"{low // 60 + i * step:02d}:00", 11, muted=True, style=look | (HIDE if i % 2 else S())))
	scale = k.box(f"{path}/scale", S(position="relative", flexGrow="1", flexBasis="0px", height="36px"), marks)
	made = [k.box(f"{path}/top", edge | border(k, "Bottom"), [k.box(f"{path}/corner", corner), scale], name="Clock")]
	lines = S(backgroundImage=f"linear-gradient(to right, {k.tone['line']} 1px, rgba(0,0,0,0) 1px)", backgroundSize=f"{share(step * 60)} 100%")
	for i, lane in enumerate(shown):
		blocks = []
		for j, item in enumerate(lane["items"]):
			at, start, end = f"{path}/{i}/{j}", _minutes(item["from"]), _minutes(item["to"])
			hue = HUES.get(status(item.get("note")) or "", "")
			late = hue in (HUES["warn"], HUES["bad"])
			bg = blend(hue, k.tone["bg"], 0.15) if late else k.tone["soft"]
			fg = readable(hue, bg, k.tone["fg"]) if late else k.tone["on_soft"]
			if not late and (i + j) % 3 == 0:
				bg, fg = k.tone["fill"], k.tone["on_fill"]
			look = column(
				"0px", position="absolute", top="7px", bottom="7px", left=share(start - low), width=f"calc({share(end - start)} - 4px)",
				boxSizing="border-box", justifyContent="center", paddingLeft="10px", paddingRight="6px", backgroundColor=bg, overflowX="hidden",
				borderLeftWidth="3px", borderLeftStyle="solid", borderLeftColor=hue if late else k.tone["fill"],
				_mobile={"paddingLeft": "6px", "paddingRight": "2px"},
			)  # fmt: skip
			blocks.append(k.box(at, look | corners("6px"), [
				write(k, f"{at}/title", item["title"], 12, weight="600", colour=fg, style=S(**CUT) | (HIDE if end - start < hours * 14 else S())),
				write(k, f"{at}/note", item.get("note"), 11, colour=fg, style=S(**CUT) | HIDE),
			], name=item["title"]))  # fmt: skip
		label = k.box(f"{path}/{i}/name", column("0px", justifyContent="center", boxSizing="border-box", paddingRight="8px") | corner, [
			write(k, f"{path}/{i}/title", lane["name"], 13, weight="600", style=S(**CUT)),
			write(k, f"{path}/{i}/note", lane.get("note"), 11, muted=True, style=S(**CUT)),
		])  # fmt: skip
		track = k.box(f"{path}/{i}/track", S(position="relative", flexGrow="1", flexBasis="0px", minHeight="58px") | lines, blocks)
		made.append(k.box(f"{path}/{i}", edge | (S() if i == len(shown) - 1 else border(k, "Bottom")), [label, track], name=lane["name"]))
	return k.box(path, column("0px", flexGrow="1"), made, name="Day plan")


# ------------------------------------------------------------------------------- route
_SPOTS = ((70, 262), (182, 178), (300, 236), (388, 112), (500, 178), (590, 62))
_PICK = {3: (0, 2, 5), 4: (0, 1, 3, 5), 5: (0, 1, 2, 3, 5), 6: (0, 1, 2, 3, 4, 5)}


def _map(k: Kit, path: str, count: int, look: Style, high: int) -> dict:
	"""An invented street plan with one route on it; no real place is shown."""
	share = high / 340  # a flat map keeps all its stops in view
	points = [(_SPOTS[i][0], round(_SPOTS[i][1] * share)) for i in _PICK[count]]
	rows, lanes_ = (round(y * share) for y in (62, 178, 262)), (round(y * share) for y in (20, 106, 146, 220, 300))
	bg, fg, fill = k.tone["bg"], k.tone["fg"], k.tone["fill"]
	park, water = blend("#2F9E62", bg, 0.18), blend("#2F86C9", bg, 0.18)
	streets = "".join(f"M-20 {y}H660" for y in rows) + "".join(f"M{x} -20V380" for x in (70, 182, 300, 388, 500, 590))
	small = "".join(f"M-20 {y}H660" for y in lanes_) + "".join(f"M{x} -20V380" for x in (126, 240, 344, 446, 546))
	drawn = f"M{points[0][0]} {points[0][1]}"
	for (_, y0), (x1, y1) in pairwise(points):
		drawn += f" H{x1} V{y1}" if y0 != y1 else f" H{x1}"
	dots = "".join(
		f'<circle cx="{x}" cy="{y}" r="13" fill="{bg}" stroke="{fill}" stroke-width="3"/>'
		f'<text x="{x}" y="{y + 4.5}" text-anchor="middle" font-size="12.5" font-weight="700" fill="{fg}">{i + 1}</text>'
		for i, (x, y) in enumerate(points)
	)
	html = (
		f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {high}" width="100%" height="100%" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
		f'<rect width="640" height="{high}" fill="{blend(fg, bg, 0.07)}"/><path transform="translate(0 {high - 340})" d="M-20 318C120 282 200 330 330 304S520 280 660 312V360H-20z" fill="{water}"/>'
		f'<rect x="182" y="{round(62 * share)}" width="118" height="{round(116 * share)}" fill="{park}"/><rect x="388" y="{round(178 * share)}" width="112" height="{round(84 * share)}" fill="{park}"/>'
		f'<path d="{small}" stroke="{bg}" stroke-width="3" fill="none"/><path d="{streets}" stroke="{bg}" stroke-width="8" fill="none"/>'
		f'<path d="{drawn}" stroke="{fill}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round" fill="none"/>{dots}</svg>'
	)
	return k.node(path, "div", look, html=html, name="Map")


def stops(k: Kit, path: str, spec: dict, size: str) -> dict:
	made = []
	number = S(display="flex", alignItems="center", justifyContent="center", width="22px", height="22px", flexShrink="0", backgroundColor=k.tone["soft"])
	for i, stop in enumerate(spec["stops"]):
		at, note = f"{path}/{i}", stop.get("note")
		state = bool(status(note))
		say = k.box(f"{at}/say", column("1px", flexGrow="1", flexBasis="0px"), [
			write(k, f"{at}/title", stop["title"], 13, weight="600", style=S(**CUT)),
			write(k, f"{at}/at", " \u00b7 ".join(t for t in (stop.get("at"), None if state else note) if t), 12, muted=True, style=S(**CUT)),
		])  # fmt: skip
		look = row("12px", **around(11, 0)) | (S() if i == len(spec["stops"]) - 1 else border(k, "Bottom"))
		no = write(k, f"{at}/no", i + 1, 11, weight="700", colour=k.tone["on_soft"], style=number | corners("99px"))
		made.append(k.box(at, look, [no, say, tag(k, f"{at}/state", note, S(flexShrink="0")) if state else None], name=stop["title"]))
	figures = [
		k.box(f"{path}/figure/{i}", column("0px", flexGrow="1", flexBasis="0px"), [
			write(k, f"{path}/figure/{i}/value", item["value"], 20, weight="600", style=S(letterSpacing="-0.02em")),
			write(k, f"{path}/figure/{i}/label", item["label"], 12, muted=True, style=S(**CUT)),
		])
		for i, item in enumerate((spec.get("figures") or [])[:3])
	]  # fmt: skip
	if figures:
		made.insert(0, k.box(f"{path}/figures", row("12px", **around(14, 0)) | border(k, "Bottom"), figures, name="Figures"))
	wide = size == "full"
	basis = "0px" if wide else "auto"
	phone = {"flexBasis": "auto", "minHeight": "0px", "height": "210px"}
	area = S(flexGrow="3", flexBasis=basis, minHeight="320px", _mobile=phone) if wide else S(height="220px" if size == "half" else "170px", flexShrink="0")
	plan = _map(k, f"{path}/map", len(spec["stops"]), area | S(minWidth="0px"), {"full": 340, "half": 220, "tile": 170}[size])
	listed = k.box(f"{path}/list", column("0px", **around(4, 20), flexGrow="2", flexBasis=basis, boxSizing="border-box", _mobile={**around(4, 16), "flexBasis": "auto"}), made, name="Stops")
	look = S(display="flex", flexGrow="1", flexDirection="row" if wide else "column", _mobile=STACKED)
	return k.box(path, look, [listed, plan] if wide else [plan, listed], name="Route")


# ------------------------------------------------------------------------------- inbox
def messages(k: Kit, path: str, spec: dict, size: str) -> dict:
	made = []
	for i, item in enumerate(spec["messages"]):
		at, mine = f"{path}/message/{i}", bool(item.get("mine"))
		bubble = S(**around(10, 14), backgroundColor=k.tone["fill" if mine else "quiet"], lineHeight="1.5") | corners("12px")
		who = k.box(f"{at}/who", row("8px", justifyContent="flex-end" if mine else "flex-start"), [
			write(k, f"{at}/from", item["from"], 12, weight="600"), write(k, f"{at}/at", item.get("at"), 11, muted=True),
		])  # fmt: skip
		say = k.box(f"{at}/say", column("5px", maxWidth="430px"), [who, write(k, f"{at}/text", item["text"], 13, colour=k.tone["on_fill"] if mine else None, style=bubble)])
		look = S(display="flex", alignItems="flex-start", columnGap="10px", justifyContent="flex-end" if mine else "flex-start", **{"paddingLeft" if mine else "paddingRight": "36px"})
		made.append(k.box(at, look, [None if mine else face(k, f"{at}/face", item["from"], 30), say], name=f"Message from {item['from']}"))
	thread = k.box(f"{path}/talk", column("16px", flexGrow="1", justifyContent="flex-end") | _pads(size), made)
	talk = k.box(f"{path}/open", column("0px", flexGrow="1", flexBasis="0px"), [thread, _reply(k, path, spec)], name="Conversation")
	listed = _threads(k, path, spec["threads"]) if spec.get("threads") and size == "full" else None
	return k.box(path, S(display="flex", flexGrow="1", minHeight="0px"), [listed, talk], name="Inbox")


def _threads(k: Kit, path: str, threads: list[dict]) -> dict:
	made = []
	for i, item in enumerate(threads):
		at = f"{path}/thread/{i}"
		top = k.box(f"{at}/top", row("8px", justifyContent="space-between"), [
			write(k, f"{at}/name", item["name"], 13, weight="600", style=S(**CUT)), write(k, f"{at}/at", item.get("at"), 11, muted=True, style=S(flexShrink="0")),
		])  # fmt: skip
		say = k.box(f"{at}/say", column("1px", flexGrow="1", flexBasis="0px"), [top, write(k, f"{at}/text", item.get("text"), 12, muted=True, style=S(**CUT))])
		look = row("10px", **around(12, 16)) | border(k, "Bottom") | (S(backgroundColor=k.tone["quiet"]) if i == 0 else S())
		made.append(k.box(at, look, [face(k, f"{at}/face", item["name"], 30), say], name=item["name"]))
	return k.box(f"{path}/threads", column("0px", width="280px", flexShrink="0", boxSizing="border-box") | border(k, "Right") | NARROW, made, name="Threads")


def _reply(k: Kit, path: str, spec: dict) -> dict | None:
	if not spec.get("reply"):
		return None
	look = row("12px", **around(9, 12), justifyContent="space-between", marginLeft="20px", marginRight="20px", marginBottom="18px", _mobile={"marginLeft": "16px", "marginRight": "16px"})
	button = S(display="flex", alignItems="center", justifyContent="center", width="28px", height="28px", flexShrink="0", backgroundColor=k.tone["fill"])
	send = k.box(f"{path}/send", button | corners("7px"), [icon(k, f"{path}/send/icon", "arrow", 16, k.tone["on_fill"])])
	return k.box(f"{path}/reply", look | border(k) | corners("10px"), [write(k, f"{path}/reply/text", spec["reply"], 13, muted=True, style=S(**CUT)), send], name="Answer box")


# ------------------------------------------------------------------------------- code
MONO = "'JetBrains Mono', Menlo, Consolas, 'Liberation Mono', monospace"
_WORDS = "const|let|await|async|import|from|return|def|for|in|if|else|new|function|select|where|true|false|null|None|True|False|curl|GET|POST|PUT|PATCH|DELETE"
_TOKEN = re.compile(rf"""(?P<note>(?:^|(?<=\s))(?:#|//|--\s).*$)|(?P<text>"[^"]*"|'[^']*')|(?P<word>\b(?:{_WORDS})\b)|(?P<number>\b\d+(?:\.\d+)?\b)""")


def _paint_line(k: Kit, value: str) -> str:
	"""One line with light colouring as inline spans; everything is escaped."""
	bg, fg = k.tone["bg"], k.tone["fg"]
	colours = {"note": k.tone["muted"], "text": readable("#3FB27F", bg, fg), "word": k.tone["accent"], "number": readable("#D9925B", bg, fg)}
	out, at = "", 0
	for match in _TOKEN.finditer(value):
		out += escape(value[at : match.start()]) + f'<span style="color: {colours[match.lastgroup]}">{escape(match[0])}</span>'
		at = match.end()
	return (out + escape(value[at:])) or "&nbsp;"


def code(k: Kit, path: str, spec: dict, size: str) -> dict:
	full = size == "full"
	look = S(
		fontFamily=MONO, fontSize="13px", lineHeight="1.75", color=k.tone["fg"], whiteSpace="pre", display="block", minHeight="22px",
		overflowX="hidden", _mobile={"whiteSpace": "pre-wrap", "overflowWrap": "anywhere", "fontSize": "12px"},
	)  # fmt: skip
	made = []
	for name, share in (("code", "3"), ("result", "2")):
		if not spec.get(name):
			continue
		lines = [k.node(f"{path}/{name}/{i}", "span", look, html=_paint_line(k, one)) for i, one in enumerate(spec[name].split("\n"))]
		box = column("0px", flexGrow=share, flexBasis="0px" if full else "auto", boxSizing="border-box", _mobile={"flexBasis": "auto"}) | _pads(size, 22, 20)
		if name == "result":
			box = box | S(backgroundColor=k.tone["quiet"]) | border(k, "Left" if full else "Top")
		made.append(k.box(f"{path}/{name}", box, lines, name=name.capitalize()))
	return k.box(path, S(display="flex", flexGrow="1", flexDirection="row" if full else "column", _mobile=STACKED), made, name="Code view")


VIEW = {
	"code": code, "board": board, "lanes": lanes, "stops": stops, "messages": messages, "figures": dashboard, "chart": dashboard, "rows": table,
}  # fmt: skip
