"""Which errors pass by themselves, and how long the first connect waits for them."""

from __future__ import annotations

import random
import time

from huf_cli.api import ApiError, NetworkError
from huf_cli.claude import ClaudeNotAnswering

GIVE_UP_SECONDS = 300
FIRST_WAIT_SECONDS = 1
MAX_WAIT_SECONDS = 30


def is_transient(error: Exception) -> bool:
	if isinstance(error, ApiError):
		return error.status in (408, 429) or error.status >= 500
	return isinstance(error, (NetworkError, ClaudeNotAnswering))


def first_connect(action, on_retry, wait, clock=time.monotonic):
	"""Run ``action`` until it works. Raises a permanent error at once, a transient one after about 5 minutes.

	``wait`` sleeps for a number of seconds; a true answer means the user wants to stop.
	"""
	give_up = clock() + GIVE_UP_SECONDS
	longest = FIRST_WAIT_SECONDS
	while True:
		try:
			return action()
		except Exception as exc:
			if not is_transient(exc):
				raise
			# Connectors that lost the site together must not all come back in the same second.
			delay = getattr(exc, "retry_after", 0) or random.uniform(longest / 2, longest)
			if clock() + delay > give_up:
				raise
			on_retry(exc, delay)
			if wait(delay):
				raise
			longest = min(longest * 2, MAX_WAIT_SECONDS)
