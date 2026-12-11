# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""No-site tests for reading an HTTP status out of an MCP SDK error (``huf.ai.mcp_support.errors``)."""

import builtins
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


@pytest.mark.skipif(not hasattr(builtins, "ExceptionGroup"), reason="ExceptionGroup needs Python 3.11+")
def test_the_status_of_a_sub_exception_counts():
	group = builtins.ExceptionGroup("task group", [_http_error(429, reason="Too Many Requests")])

	assert _has_status_code(group, "429") and _is_retryable_status(group)
	assert not _has_status_code(group, "401")


def test_a_numeric_response_status_wins_over_digits_in_the_text():
	error = _http_error(404, reason="Not Found 500")

	assert _has_status_code(error, "404") and not _has_status_code(error, "500")


@pytest.mark.parametrize(
	"text",
	[
		"timed out after 500 ms",
		"parse error at line 404 of config",
		"retried 503 times",
		"waited 5.03 seconds and 500.5 more",
		"item 429 of 1000 failed",
	],
)
def test_a_bare_number_in_prose_is_not_a_status(text):
	"""``Exception("timed out after 500 ms")`` was retried as a server error."""
	error = Exception(text)

	assert not _is_retryable_status(error)
	assert not any(_has_status_code(error, code) for code in ("404", "429", "500", "503"))


@pytest.mark.parametrize(
	("text", "code"),
	[
		("Server returned HTTP 503.", "503"),  # the full stop ends the sentence
		("The upstream said HTTP 502, giving up", "502"),
		("HTTP/1.1 504 Gateway Timeout", "504"),
		("request failed with status 500.", "500"),
		("status_code=502", "502"),
		("Error code: 503 - upstream failure", "503"),
		("Server error '500 Internal Server Error' for url 'http://127.0.0.1:50041/api/v2/mcp'", "500"),
		("429 Too Many Requests", "429"),
		("first line\n503 Service Unavailable", "503"),
	],
)
def test_a_status_named_as_one_is_found_wherever_it_stands_in_the_text(text, code):
	assert _has_status_code(Exception(text), code)
	assert _is_retryable_status(Exception(text)) is (code in {"429"} or code.startswith("5"))


@pytest.mark.parametrize("text", ["HTTP 5031", "HTTP 5.03", "status 1503", "HTTP 503x"])
def test_a_longer_number_after_a_status_word_is_not_that_status(text):
	assert not _has_status_code(Exception(text), "503")
