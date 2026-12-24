import threading

import pytest
from conftest import wait_until
from huf_cli import connector as connector_module
from huf_cli.api import Client
from huf_cli.connector import Connector, ConnectorStopped


@pytest.fixture
def running(site, fake_claude):
	"""Start a connector in a thread; ``ended`` receives the reason it stopped."""
	ended = []
	conn = Connector(Client(site.url, "huf_sk_secret"), fake_claude.path, say=lambda *_: None)

	def serve():
		try:
			conn.run()
		except ConnectorStopped as exc:
			ended.append(str(exc))

	thread = threading.Thread(target=serve)

	def start():
		thread.start()
		return conn, thread, ended

	yield start
	conn.stop.set()
	if thread.ident:
		thread.join(15)
		assert not thread.is_alive()


def test_a_turn_is_claimed_answered_and_posted_back(site, running, turn):
	site.turns.append({**turn, "knowledge": ""})
	running()
	assert site.got_result.wait(10)
	assert site.results == [
		{
			"status": "success",
			"text": "echo: secret prompt text",
			"usage": {"input_tokens": 3, "output_tokens": 5},
			"claim": "claim-token-secret",
		}
	]
	assert "/brains/turns/t1/result" in site.paths()
	headers = {k.lower(): v for k, v in site.requests[0][2].items()}
	assert headers["x-huf-api-key"] == "huf_sk_secret"


def test_connect_reports_the_subscription_login(site, running):
	running()
	assert wait_until(lambda: "/brains/claim" in site.paths())
	path, body, _headers = site.requests[0]
	assert path == "/brains/connect"
	assert body["brain"] == "claude" and body["auth_method"] == "claude.ai" and body["cli_version"] == "9.9.9 (fake)"


def test_a_cancelled_turn_stops_the_local_process(site, running, turn, monkeypatch):
	monkeypatch.setattr(connector_module, "HEARTBEAT_SECONDS", 0.2)
	site.turn_state = "cancelled"
	site.turns.append({**turn, "prompt": "HANG", "timeout_seconds": 60})
	running()
	assert site.got_result.wait(15)
	assert site.results[0]["status"] == "error"


def test_an_expired_connector_registers_again(site, running, turn):
	site.claim_errors.append("expired")
	site.turns.append(turn)
	running()
	assert site.got_result.wait(10)
	assert site.paths().count("/brains/connect") == 2


@pytest.mark.parametrize(("reason", "text"), [("replaced", "took over"), ("disconnected", "disconnected")])
def test_a_replaced_or_disconnected_connector_stops(site, running, reason, text):
	site.claim_errors.append(reason)
	_conn, thread, ended = running()
	thread.join(10)
	assert text in ended[0]
	assert site.paths().count("/brains/connect") == 1
