"""N-2: a decision that lands right after the card must wait for the parking run's commit, not 404. No DB."""

from unittest.mock import patch

import pytest

from huf.ai import tool_confirmation as tc
from huf.ai.tool_confirmation import locking


def test_row_visible_after_late_commit():
	seen = iter([None, None, "CONF-1"])
	with patch.object(tc.frappe.db, "exists", side_effect=lambda *a, **k: next(seen)), patch.object(
		tc.frappe.db, "rollback"
	) as rb, patch.object(tc.time, "sleep") as sl:
		assert tc._row_visible("CONF-1") is True
	assert rb.call_count == 2 and sl.call_count == 2


def test_row_never_appears_is_still_not_found():
	with patch.object(tc.frappe.db, "exists", return_value=None), patch.object(
		tc.frappe.db, "rollback"
	), patch.object(tc.time, "sleep"):
		with pytest.raises(tc.NotFound):
			tc.decide("CONF-X", False)


def test_existing_row_does_not_wait():
	with patch.object(tc.frappe.db, "exists", return_value="CONF-1"), patch.object(tc.time, "sleep") as sl:
		assert tc._row_visible("CONF-1") is True
	sl.assert_not_called()


def test_row_visible_does_not_wait_for_a_malformed_id():
	from unittest.mock import patch

	with patch.object(locking, "time") as clock:
		for bad in (None, "", "a b", "x" * 200, 5):
			assert tc._row_visible(bad) is False
	clock.sleep.assert_not_called()


def test_row_visible_wait_is_capped():
	from unittest.mock import MagicMock, patch

	frappe = MagicMock()
	frappe.db.exists.return_value = False
	with patch.object(locking, "frappe", frappe), patch.object(locking, "time") as clock:
		assert tc._row_visible("ATC-2026-00001") is False
	assert sum(c.args[0] for c in clock.sleep.call_args_list) <= 1.2


def test_lock_wait_timeout_is_retried_then_succeeds():
	doc = object()
	with patch.object(
		tc.frappe, "get_doc", side_effect=[tc.frappe.QueryTimeoutError(), doc]
	) as gd, patch.object(tc.frappe.db, "rollback") as rb, patch.object(tc.time, "sleep"):
		assert tc._lock_for_decide("CONF-1") is doc
	assert gd.call_count == 2 and rb.call_count == 1


def test_lock_wait_timeout_gives_up_after_retries_with_rollback():
	with patch.object(tc.frappe, "get_doc", side_effect=tc.frappe.QueryTimeoutError()) as gd, patch.object(
		tc.frappe.db, "rollback"
	) as rb, patch.object(tc.time, "sleep"):
		with pytest.raises(tc.frappe.QueryTimeoutError):
			tc._lock_for_decide("CONF-1")
	assert gd.call_count == 3 and rb.call_count >= 2
