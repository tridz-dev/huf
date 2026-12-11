# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""No-site tests for reading an HTTP status out of an MCP SDK error (``huf.ai.mcp_support.errors``)."""

from types import SimpleNamespace

import pytest

from huf.ai.mcp_support.errors import _has_status_code, _is_retryable_status


def _http_error(status, url="http://127.0.0.1:50041/api/v2/mcp", reason="Unauthorized"):
	"""The shape mcp<2 raises: httpx.HTTPStatusError, whose text holds the URL."""
	error = Exception(f"Client error '{status} {reason}' for url '{url}'")
	error.response = SimpleNamespace(status_code=status)
	return error


@pytest.mark.parametrize("port", ["50041", "8500", "15030"])
def test_a_port_that_contains_a_status_is_not_that_status(port):
	"""A 401 from ``:50041`` used to read as a 500 and was retried for 15 seconds."""
	error = _http_error(401, url=f"http://127.0.0.1:{port}/api/v2/mcp")

	assert _has_status_code(error, "401")
	assert not _has_status_code(error, "500") and not _is_retryable_status(error)


def test_a_status_in_the_message_of_an_error_without_one_still_counts():
	assert _is_retryable_status(Exception("Error code: 503 - upstream failure"))
	assert _has_status_code(Exception("429 Too Many Requests"), "429")


def test_digits_in_a_url_never_count_when_there_is_no_status():
	error = Exception("connect failed for url 'https://host.example/v500/mcp:5030'")

	assert not _is_retryable_status(error)


def test_the_status_of_a_sub_exception_counts():
	group = ExceptionGroup("task group", [_http_error(429, reason="Too Many Requests")])

	assert _has_status_code(group, "429") and _is_retryable_status(group)
	assert not _has_status_code(group, "401")


def test_a_numeric_response_status_wins_over_digits_in_the_text():
	error = _http_error(404, reason="Not Found 500")

	assert _has_status_code(error, "404") and not _has_status_code(error, "500")
