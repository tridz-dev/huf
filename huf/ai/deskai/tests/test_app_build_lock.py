"""The app-build lock must survive the site cache being cleared mid-build (live benchmark: HTTP 500
LockNotOwnedError after a successful apply on ERPNext sites)."""

from unittest import mock

import pytest
from redis.exceptions import LockError, LockNotOwnedError

from huf.ai.deskai.app_builder import build_runs


def _cache(lock):
	cache = mock.Mock()
	cache.make_key.side_effect = lambda k: k
	cache.lock.return_value = lock
	return cache


def test_lost_lock_at_release_is_not_an_error():
	lock = mock.Mock(); lock.acquire.return_value = True; lock.release.side_effect = LockNotOwnedError("gone")
	with mock.patch.object(build_runs.frappe, "cache", return_value=_cache(lock)):
		with build_runs.held_lock("k", timeout=5) as held:
			assert held is lock
	lock.release.assert_called_once()


def test_busy_lock_refuses_and_body_errors_still_raise():
	busy = mock.Mock(); busy.acquire.return_value = False
	with mock.patch.object(build_runs.frappe, "cache", return_value=_cache(busy)):
		with pytest.raises(LockError):
			with build_runs.held_lock("k", timeout=5):
				pass
	ok = mock.Mock(); ok.acquire.return_value = True
	with mock.patch.object(build_runs.frappe, "cache", return_value=_cache(ok)):
		with pytest.raises(ValueError):
			with build_runs.held_lock("k", timeout=5):
				raise ValueError("boom")
	ok.release.assert_called_once()
