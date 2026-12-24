"""What a hostile or broken site can put on the terminal or into memory."""

import threading

import pytest
from conftest import wait_until
from huf_cli import api, main as main_module
from huf_cli.api import ApiError, Client, NetworkError
from huf_cli.connector import Connector
from huf_cli.login import device_login
from huf_cli.terminal import clean, clean_line

HOSTILE = "a\x1b]52;c;eA==\x07b\x9b2Jc\r\nd\u202ee\x7f\ud800"


def _printable(text):
	return not any(ord(c) < 32 or 127 <= ord(c) < 160 or c in "\u202e\ud800" for c in text)


def test_control_characters_are_removed():
	assert clean(HOSTILE) == "a]52;c;eA==b2Jc\nde"
	assert clean_line(HOSTILE) == "a]52;c;eA==b2Jc de"
	assert clean("caf\u00e9\tna\u00efve\n\u0645\u0631\u062d\u0628\u0627 \u4f60\u597d") == "caf\u00e9\tna\u00efve\n\u0645\u0631\u062d\u0628\u0627 \u4f60\u597d"


def _override(site, monkeypatch, path, data):
	answer = site.answer
	monkeypatch.setattr(site, "answer", lambda p, body: (200, {"data": data}, {}) if p == path else answer(p, body))


def test_sign_in_messages_are_clean(site, home, monkeypatch):
	code = {"device_code": "d", "user_code": HOSTILE, "verification_uri": HOSTILE, "interval": 1, "expires_in": 60}
	_override(site, monkeypatch, "/auth/device/code", code)
	_override(site, monkeypatch, "/auth/device/token", {"api_key": "k", "user": HOSTILE})
	said = []
	device_login(site.url, say=said.append, sleep=lambda _s: None)
	assert len(said) == 2 and all(_printable(line) for line in said)


def test_connector_messages_are_clean(site, fake_claude, turn):
	said = []
	conn = Connector(Client(site.url, "k"), fake_claude.path, say=said.append)
	conn._serve({**turn, "conversation_id": HOSTILE})
	assert len(said) == 1 and "success" in said[0] and _printable(said[0])


def test_api_errors_are_clean():
	assert _printable(str(ApiError(400, "code", HOSTILE)))


def test_an_answer_keeps_its_lines_but_no_control_characters(site, capsys, monkeypatch):
	_override(site, monkeypatch, "/responses", {"conversation_id": HOSTILE, "response_id": "r", "status": "completed", "output": HOSTILE})
	assert main_module._run_turn(Client(site.url, "k"), "Agent", "hi", None, 5) == 0
	out, err = capsys.readouterr()
	assert out == clean(HOSTILE) + "\n"
	assert _printable(err.rstrip("\n"))


def test_an_oversized_answer_is_not_read(site, monkeypatch):
	monkeypatch.setattr(api, "MAX_RESPONSE_BYTES", 100)
	_override(site, monkeypatch, "/brains", {"label": "x" * 200})
	with pytest.raises(NetworkError, match="too large"):
		Client(site.url, "k").get("/brains")


def test_an_oversized_error_is_not_read(site, monkeypatch):
	monkeypatch.setattr(api, "MAX_ERROR_BYTES", 10)
	with pytest.raises(ApiError) as caught:
		Client(site.url, "k").get("/nothing")
	assert (caught.value.status, caught.value.code) == (404, "http_error")


def test_a_site_that_never_waits_is_not_polled_in_a_tight_loop(site, fake_claude, monkeypatch):
	_override(site, monkeypatch, "/brains/claim", {"turn": None})
	conn = Connector(Client(site.url, "k"), fake_claude.path, say=lambda *_: None)
	thread = threading.Thread(target=conn.run)
	thread.start()
	assert wait_until(lambda: site.paths().count("/brains/claim") >= 2)
	assert not wait_until(lambda: site.paths().count("/brains/claim") >= 5, 1.5)
	conn.stop.set()
	thread.join(10)
	assert not thread.is_alive()
