"""Pure cron helpers for schedule triggers (no database)."""

from __future__ import annotations

from datetime import datetime, timedelta


def cron_is_due(cron: str, minute: datetime) -> bool:
	"""True when the 5-part ``cron`` fires exactly at ``minute`` (seconds are ignored)."""
	from croniter import croniter

	if not isinstance(cron, str) or len(cron.split()) != 5 or not croniter.is_valid(cron):
		return False
	minute = minute.replace(second=0, microsecond=0)
	# Previous fire time strictly before (minute + 1s) is `minute` iff the cron matches `minute`.
	return croniter(cron, minute + timedelta(seconds=1)).get_prev(datetime) == minute


def latest_due_minute(cron: str, now: datetime, window_seconds: int = 60) -> datetime | None:
	"""The most recent minute at or before ``now`` (and after ``now - window_seconds``) on which ``cron`` fires.

	The scheduler only ticks every ``scheduler_tick_interval`` seconds (Frappe default: 240; Huf sets 60), so asking
	"does the cron match this exact minute" would miss most runs (a daily 09:00 flow would fire on one
	tick in four). Looking back over one tick window fires each due minute exactly once.
	"""
	from croniter import croniter

	if not isinstance(cron, str) or len(cron.split()) != 5 or not croniter.is_valid(cron):
		return None
	now = now.replace(second=0, microsecond=0)
	latest = croniter(cron, now + timedelta(seconds=1)).get_prev(datetime)
	return latest if latest > now - timedelta(seconds=max(window_seconds, 60)) else None
