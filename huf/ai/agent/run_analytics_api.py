"""Read-only aggregate API for execution analytics."""

from __future__ import annotations

import json

import frappe
from frappe.utils import add_to_date, convert_utc_to_system_timezone, get_datetime, now_datetime

from huf.ai.agent.run_analytics import DIMENSION_FIELDS, TERMINAL_STATUSES


ROLLUP_DOCTYPE = "Agent Run Analytics Rollup"
MAX_WINDOW_DAYS = 93
ROLLUP_FIELDS = [
    "bucket_start",
    "agent",
    "provider",
    "model",
    "run_kind",
    "conversation",
    "run_count",
    "success_count",
    "failed_count",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "cache_creation_tokens",
    "total_cost",
    "duration_ms_sum",
    "duration_count",
    "composition_totals",
    "last_recomputed_at",
]


def _to_system_naive(dt):
    """Normalise a datetime to the site's naive local convention.

    now_datetime() and every MariaDB datetime this module compares against
    are naive, in the site's configured system timezone (System Settings ->
    Time Zone, whatever that is set to -- not assumed to be UTC). But
    get_datetime() on an ISO string carrying an offset/Z suffix -- exactly
    what a browser's Date.toISOString() sends -- returns a timezone-AWARE
    UTC datetime. Comparing/subtracting that against a naive value raises
    TypeError; naively stripping tzinfo instead would silently shift the
    window by the site's UTC offset (checked live at 2026-08-24: this site
    is Asia/Kolkata, UTC+5:30 -- a blind strip is off by 5.5 hours, not off
    by nothing). Route through Frappe's own system-timezone conversion,
    which reads the site's configured timezone rather than assuming one.
    """
    if dt.tzinfo is not None:
        dt = convert_utc_to_system_timezone(dt).replace(tzinfo=None)
    return dt


def _require_analytics_access():
    user = frappe.session.user
    if "System Manager" in frappe.get_roles(user):
        return
    from huf.permissions import has_capability, get_user_huf_role
    if get_user_huf_role(user) in ("Huf Admin", "Huf Manager") or has_capability(user, "agent.view_all"):
        return
    frappe.throw("Execution analytics requires Agent view permission", frappe.PermissionError)


def _query_rollups(granularity: str, start, end) -> list[dict]:
    return frappe.db.get_all(
        ROLLUP_DOCTYPE,
        filters={"granularity": granularity, "bucket_start": ["between", [start, end]]},
        fields=ROLLUP_FIELDS,
        order_by="bucket_start asc",
        limit_page_length=0,
    )


def _unpriced_runs_query(select_columns, start, end):
    """Base query over runs in the window whose cost could not be determined.

    An unpriced run is stored with cost 0 but is not free: its cost_source is
    "unknown" or its cost_calculation_status is "unavailable"/"failed". Read
    live from Agent Run (the rollup table does not carry this).
    """
    run = frappe.qb.DocType("Agent Run")
    query = (
        frappe.qb.from_(run)
        .select(*select_columns(run))
        .where(run.status.isin(list(TERMINAL_STATUSES)))
        .where(run.start_time >= start)
        .where(run.start_time <= end)
        .where(run.run_kind != "draft_test")
        # Only runs that actually consumed tokens: a run that failed before
        # reaching the model has nothing to price.
        .where((run.input_tokens > 0) | (run.output_tokens > 0))
        .where(
            (run.cost_source == "unknown")
            | run.cost_calculation_status.isin(["unavailable", "failed"])
        )
    )
    return run, query


def _count_unpriced_runs(start, end, dimension: str, entity: str | None) -> int:
    """Count unpriced runs in the window (optionally for one dimension entity)."""
    from frappe.query_builder.functions import Count

    run, query = _unpriced_runs_query(lambda r: [Count(r.name)], start, end)
    if entity:
        query = query.where(run[dimension] == entity)
    try:
        rows = query.run()
        return int((rows[0][0] if rows else 0) or 0)
    except Exception:
        frappe.log_error(title="Huf analytics: unpriced run count failed")
        return 0


def _count_unpriced_runs_by_dimension(start, end, dimension: str) -> dict | None:
    """Unpriced run counts keyed by dimension value, from one grouped query.

    Empty dimension values are keyed "Unknown" to match the breakdown rows.
    Returns None on failure so callers can leave the per-row key off.
    """
    from frappe.query_builder.functions import Count

    run, query = _unpriced_runs_query(lambda r: [r[dimension], Count(r.name)], start, end)
    try:
        counts: dict = {}
        for value, count in query.groupby(run[dimension]).run():
            key = value or "Unknown"
            counts[key] = counts.get(key, 0) + int(count or 0)
        return counts
    except Exception:
        frappe.log_error(title="Huf analytics: per-dimension unpriced run count failed")
        return None


def _attach_unpriced_runs(breakdowns, start, end, dimension: str) -> None:
    """Add `unpriced_runs` to each breakdown row (skipped entirely on error)."""
    if not breakdowns:
        return
    counts = _count_unpriced_runs_by_dimension(start, end, dimension)
    if counts is None:
        return
    for breakdown in breakdowns:
        # Live count vs. rollup run_count can drift at window edges; never exceed it.
        breakdown["unpriced_runs"] = min(counts.get(breakdown.get("dimension"), 0), breakdown.get("run_count") or 0)


def _add_derived_rates(row: dict) -> None:
    """Add success_rate/average_duration_ms/cache_ratio to a summary-shaped dict, in place.

    The frontend's ExecutionAnalyticsSummary type declares these three as
    `number | null` on every series bucket and breakdown row, not just the
    top-level summary -- series/breakdowns are typed as
    `Array<ExecutionAnalyticsSummary & {...}>`, the same type. Skipping this
    on series/breakdown rows previously left the keys entirely absent
    (`undefined` in JS, not `null`), which a `=== null` guard does not catch,
    so `undefined.toFixed(...)` crashed the whole page the first time a
    breakdown row existed. Must be called on every row this response emits.
    """
    row["success_rate"] = (row["success_count"] / row["run_count"] * 100) if row["run_count"] else None
    row["average_duration_ms"] = (row["duration_ms_sum"] / row["duration_count"]) if row["duration_count"] else None
    row["cache_ratio"] = (row["cached_tokens"] / row["input_tokens"] * 100) if row["input_tokens"] else None


def _filter_rows_by_entity(rows: list[dict], dimension: str, entity: str | None) -> list[dict]:
    """Restrict rollup rows to those whose `dimension` field equals `entity`.

    A falsy `entity` (None or "") is a no-op passthrough -- the caller wants
    the unfiltered rows, matching the existing dimension-only behaviour. Only
    an exact equality match on `row.get(dimension)` counts; a row missing the
    dimension key (`.get` returns None) only matches when `entity` is itself
    None, which the falsy check above already routes to passthrough, so in
    practice it never happens through this path.
    """
    if not entity:
        return rows
    return [row for row in rows if row.get(dimension) == entity]


def _load_composition_totals(raw) -> dict:
    """Parse a rollup row's composition_totals JSON string.

    NULL, empty, malformed JSON, and non-dict values all degrade to "no data"
    (an empty dict), matching the "not measured" semantics the rollup writes.
    Never raises.
    """
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _accumulate_composition(totals: dict, segment_tokens: dict) -> None:
    """Fold one rollup row's composition totals into a running total.

    Mirrors `huf.ai.agent.run_analytics._accumulate_composition`: `None` means
    "could not be counted" and must propagate as unknown, never be coerced to
    0. A segment's total becomes (and stays) `None` as soon as any
    contributing row reports `None` for it.
    """
    for segment, value in segment_tokens.items():
        if segment in totals and totals[segment] is None:
            continue
        if value is None:
            totals[segment] = None
        elif isinstance(value, (int, float)):
            totals[segment] = (totals.get(segment) or 0) + value
        # Non-numeric, non-None values are ignored rather than raising.


@frappe.whitelist(methods=["GET"])
def get_execution_analytics(
    from_date: str | None = None,
    to_date: str | None = None,
    granularity: str = "hour",
    dimension: str = "provider",
    entity: str | None = None,
):
    """Return execution analytics; auto-refreshes rollups if empty."""
    _require_analytics_access()
    if granularity not in {"hour", "day"}:
        frappe.throw("granularity must be 'hour' or 'day'")
    if dimension not in DIMENSION_FIELDS:
        frappe.throw(f"dimension must be one of {', '.join(DIMENSION_FIELDS)}")
    # from_date/to_date arrive as ISO strings with an offset/Z suffix (the
    # frontend sends Date.toISOString()), which get_datetime() parses as
    # timezone-aware. now_datetime()/add_to_date() and every bucket_start
    # this gets compared against are naive, in the site's own timezone --
    # see _to_system_naive's docstring for why a blind tzinfo strip would
    # be silently wrong rather than merely inconsistent.
    end = _to_system_naive(get_datetime(to_date)) if to_date else now_datetime()
    start = _to_system_naive(get_datetime(from_date)) if from_date else add_to_date(end, days=-7)
    if start > end or (end - start).days > MAX_WINDOW_DAYS:
        frappe.throw(f"Date range must be between zero and {MAX_WINDOW_DAYS} days")
    if not frappe.db.exists("DocType", ROLLUP_DOCTYPE):
        # Same shape as the populated response, so a client never has to branch on
        # which keys exist -- only on whether they are empty.
        return {
            "summary": {},
            "series": [],
            "breakdowns": [],
            "composition_totals": {},
            "metadata": {
                "granularity": granularity,
                "dimension": dimension,
                "entity": entity,
                "freshness": None,
                "breakdowns_total_count": 0,
            },
        }

    rows = _query_rollups(granularity, start, end)

    # If rollups are empty for this window, attempt a quick backfill refresh once and re-query
    if not rows and frappe.db.exists("Agent Run"):
        from huf.ai.agent.run_analytics import refresh_rollups
        refresh_rollups(full_backfill=True)
        rows = _query_rollups(granularity, start, end)

    rows = _filter_rows_by_entity(rows, dimension, entity)

    summary = {
        "run_count": 0,
        "success_count": 0,
        "failed_count": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "cache_creation_tokens": 0,
        "total_cost": 0,
        "duration_ms_sum": 0,
        "duration_count": 0,
    }
    series_by_bucket, breakdown_by_dimension = {}, {}
    composition_totals: dict = {}
    freshness = None
    for row in rows:
        row = dict(row)
        for key in summary:
            summary[key] += row.get(key) or 0
        bucket = series_by_bucket.setdefault(row["bucket_start"], {"bucket_start": row["bucket_start"], **{key: 0 for key in summary}})
        for key in summary:
            bucket[key] += row.get(key) or 0
        if not entity:
            dimension_value = row.get(dimension) or "Unknown"
            breakdown = breakdown_by_dimension.setdefault(dimension_value, {"dimension": dimension_value, **{key: 0 for key in summary}})
            for key in summary:
                breakdown[key] += row.get(key) or 0
        _accumulate_composition(composition_totals, _load_composition_totals(row.get("composition_totals")))
        if row.get("last_recomputed_at") and (freshness is None or row["last_recomputed_at"] > freshness):
            freshness = row["last_recomputed_at"]
    summary["unpriced_runs"] = _count_unpriced_runs(start, end, dimension, entity)
    _add_derived_rates(summary)
    for bucket in series_by_bucket.values():
        _add_derived_rates(bucket)
    for breakdown in breakdown_by_dimension.values():
        _add_derived_rates(breakdown)
    _attach_unpriced_runs(list(breakdown_by_dimension.values()), start, end, dimension)
    breakdowns_total_count = len(breakdown_by_dimension)
    return {
        "summary": summary,
        "series": list(series_by_bucket.values()),
        "breakdowns": sorted(breakdown_by_dimension.values(), key=lambda item: item["run_count"], reverse=True)[:10],
        "composition_totals": composition_totals,
        "metadata": {
            "granularity": granularity,
            "dimension": dimension,
            "entity": entity,
            "from": start,
            "to": end,
            "freshness": freshness,
            "source": "scheduled_rollup",
            "breakdowns_total_count": breakdowns_total_count,
        },
    }
