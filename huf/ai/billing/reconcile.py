# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Estimated (Huf) vs billed (provider) cost. Read-only: never writes runs, prices or settings."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

import frappe

SUGGESTION_MIN_PCT = 5.0
SUGGESTION_MIN_DAYS = 3
GROUP_BYS = ("day_model", "model", "day")
MAX_DAYS = 366


def _f(value) -> float:
	try:
		return float(value or 0)
	except (TypeError, ValueError):
		return 0.0


def to_utc_date(value, tzname: str | None) -> str:
	"""UTC calendar day (YYYY-MM-DD) of a naive datetime stored in the site timezone."""
	if isinstance(value, str):
		value = datetime.fromisoformat(value)
	if value.tzinfo is None:
		try:
			from zoneinfo import ZoneInfo

			value = value.replace(tzinfo=ZoneInfo(tzname)) if tzname else value.replace(tzinfo=timezone.utc)
		except Exception:
			value = value.replace(tzinfo=timezone.utc)
	return value.astimezone(timezone.utc).date().isoformat()


def utc_window_in_site_tz(from_date: date, to_date: date, tzname: str | None) -> tuple[datetime, datetime]:
	"""Naive site-timezone bounds covering the UTC days ``[from_date, to_date]``."""
	lo = datetime.combine(from_date, time.min, tzinfo=timezone.utc)
	hi = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=timezone.utc)
	try:
		from zoneinfo import ZoneInfo

		tz = ZoneInfo(tzname) if tzname else timezone.utc
	except Exception:
		tz = timezone.utc
	return lo.astimezone(tz).replace(tzinfo=None), hi.astimezone(tz).replace(tzinfo=None)


_SNAPSHOT_LIST_COST = (
	"CASE WHEN JSON_VALID(pricing_snapshot) AND JSON_VALUE(pricing_snapshot, '$.list_cost') IS NOT NULL "
	"THEN CAST(JSON_VALUE(pricing_snapshot, '$.list_cost') AS DECIMAL(24,9)) ELSE cost END"
)


def collect_estimated(from_date: date, to_date: date) -> tuple[list[dict], bool]:
	"""Per UTC day and AI Model: ``(rows, truncated)`` with net cost, list cost and run count.

	Aggregated in SQL (GROUP BY provider, model for each UTC day; read-only), so no run rows are
	loaded. Each UTC day is one query over its site-timezone bounds, which stays correct across
	DST and needs no timezone tables. More than ``MAX_DAYS`` days is cut to the latest days and
	reported as ``truncated``.
	"""
	tzname = None
	try:
		tzname = frappe.utils.get_system_timezone()
	except Exception:
		pass
	truncated = False
	if (to_date - from_date).days + 1 > MAX_DAYS:
		from_date = to_date - timedelta(days=MAX_DAYS - 1)
		truncated = True
	buckets: dict[tuple, dict] = {}
	day = from_date
	while day <= to_date:
		lo, hi = utc_window_in_site_tz(day, day, tzname)
		rows = frappe.db.sql(
			f"""
			SELECT provider, model, SUM(cost) AS net, SUM({_SNAPSHOT_LIST_COST}) AS list_cost, COUNT(*) AS runs
			FROM `tabAgent Run`
			WHERE creation >= %(lo)s AND creation < %(hi)s
				AND model IS NOT NULL AND model != '' AND cost IS NOT NULL
			GROUP BY provider, model
			""",
			{"lo": lo, "hi": hi},
			as_dict=True,
		)
		for r in rows:
			b = buckets.setdefault(
				(day.isoformat(), r["model"]),
				{"date": day.isoformat(), "model": r["model"], "net": 0.0, "list": 0.0, "runs": 0},
			)
			b["net"] += _f(r["net"])
			b["list"] += _f(r["list_cost"])
			b["runs"] += int(r["runs"] or 0)
		day += timedelta(days=1)
	return list(buckets.values()), truncated


def collect_billed(from_date: date, to_date: date) -> list[dict]:
	return frappe.get_all(
		"AI Billed Cost",
		filters={"date": ["between", [from_date.isoformat(), to_date.isoformat()]]},
		fields=["billing_account", "date", "model", "ai_model", "amount", "currency"],
		limit_page_length=0,
	)


def _pct(variance: float, billed: float):
	return round(variance / billed * 100.0, 2) if billed else None


def suggest_calibration(per_model: dict[str, dict]) -> list[dict]:
	"""Display-only hints for models whose estimate is persistently off. Never applied."""
	out = []
	for model, data in sorted(per_model.items()):
		if data["days"] < SUGGESTION_MIN_DAYS or data["estimated"] <= 0 or data["billed"] <= 0:
			continue
		pct = (data["billed"] - data["estimated"]) / data["estimated"] * 100.0
		if abs(pct) < SUGGESTION_MIN_PCT:
			continue
		direction = "under" if pct > 0 else "over"
		out.append(
			{
				"model": model,
				"percent": round(abs(pct), 1),
				"direction": direction,
				"days": data["days"],
				"message": (
					f"Estimated is {abs(pct):.0f}% {direction} billed for {model} over {data['days']} days; "
					"check custom price or cache rates."
				),
			}
		)
	return out


def build_reconciliation(estimated: list[dict], billed: list[dict], group_by: str = "day_model") -> dict:
	"""Join estimated and billed rows. ``billed`` rows carry ``date``, ``model`` (provider label),
	``ai_model`` (mapped AI Model or empty) and ``amount``; ``estimated`` rows ``date``, ``model``,
	``net``, ``list``, ``runs``."""
	if group_by not in GROUP_BYS:
		group_by = "day_model"
	cells: dict[tuple, dict] = {}
	unmapped: dict[str, float] = defaultdict(float)
	billed_days = {b["date"] for b in billed}
	mapped_billed = total_billed = 0.0

	def cell(day, model):
		key = (day, model)
		return cells.setdefault(
			key, {"date": day, "model": model, "estimated_net": 0.0, "estimated_list": 0.0, "billed": 0.0, "runs": 0, "mapped": True}
		)

	for b in billed:
		amount = _f(b["amount"])
		total_billed += amount
		model = b.get("ai_model") or b.get("model") or "(unlabelled)"
		c = cell(b["date"], model)
		c["billed"] += amount
		if b.get("ai_model"):
			mapped_billed += amount
		else:
			c["mapped"] = False
			unmapped[b.get("model") or "(unlabelled)"] += amount
	est_in_synced = total_est = 0.0
	for e in estimated:
		c = cell(e["date"], e["model"])
		c["estimated_net"] += e["net"]
		c["estimated_list"] += e["list"]
		c["runs"] += e["runs"]
		total_est += e["net"]
		if e["date"] in billed_days:
			est_in_synced += e["net"]

	def finish(c):
		c["variance"] = round(c["billed"] - c["estimated_net"], 6)
		c["variance_pct"] = _pct(c["variance"], c["billed"])
		for k in ("estimated_net", "estimated_list", "billed"):
			c[k] = round(c[k], 6)
		return c

	if group_by == "day_model":
		rows = list(cells.values())
	else:
		keyed: dict = {}
		for c in cells.values():
			k = c["date"] if group_by == "day" else c["model"]
			g = keyed.setdefault(
				k,
				{"date": k if group_by == "day" else None, "model": k if group_by == "model" else None,
				 "estimated_net": 0.0, "estimated_list": 0.0, "billed": 0.0, "runs": 0, "mapped": True},
			)
			for f in ("estimated_net", "estimated_list", "billed", "runs"):
				g[f] += c[f]
			g["mapped"] = g["mapped"] and c["mapped"]
		rows = list(keyed.values())
	rows = [finish(r) for r in sorted(rows, key=lambda r: (r["date"] or "", r["model"] or ""))]

	per_model: dict[str, dict] = {}
	for c in cells.values():
		if not c["mapped"]:
			continue
		m = per_model.setdefault(c["model"], {"estimated": 0.0, "billed": 0.0, "dates": set()})
		if c["date"] in billed_days:
			m["estimated"] += c["estimated_net"]
			m["billed"] += c["billed"]
			m["dates"].add(c["date"])
	for m in per_model.values():
		m["days"] = len(m["dates"])

	totals = {
		"estimated_net": round(sum(c["estimated_net"] for c in cells.values()), 6),
		"estimated_list": round(sum(c["estimated_list"] for c in cells.values()), 6),
		"billed": round(total_billed, 6),
	}
	totals["variance"] = round(totals["billed"] - totals["estimated_net"], 6)
	totals["variance_pct"] = _pct(totals["variance"], totals["billed"])
	return {
		"rows": rows,
		"totals": totals,
		"coverage": {
			"billed_mapped_share": round(mapped_billed / total_billed, 4) if total_billed else None,
			"estimated_in_synced_days_share": round(est_in_synced / total_est, 4) if total_est else None,
			"synced_days": len(billed_days),
			"unmapped_models": [{"model": k, "billed": round(v, 6)} for k, v in sorted(unmapped.items())],
		},
		"calibration": suggest_calibration(per_model),
	}


def get_reconciliation(from_date, to_date, group_by: str = "day_model") -> dict:
	from_d = date.fromisoformat(str(from_date)[:10])
	to_d = date.fromisoformat(str(to_date)[:10])
	if to_d < from_d:
		from_d, to_d = to_d, from_d
	estimated, truncated = collect_estimated(from_d, to_d)
	result = build_reconciliation(estimated, collect_billed(from_d, to_d), group_by)
	result.update(
		{"from_date": from_d.isoformat(), "to_date": to_d.isoformat(), "group_by": group_by, "truncated": truncated}
	)
	return result
