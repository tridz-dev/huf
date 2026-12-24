"""Which errors are retried, which ones end the connector, and the exit code either way."""

import json
import subprocess
import threading

import pytest
from conftest import SUBSCRIPTION, wait_until
from huf_cli import claude, connector as connector_module, credentials, main as main_module, retry
from huf_cli.api import ApiError, Client, NetworkError
from huf_cli.connector import Connector
from huf_cli.login import device_login
from huf_cli.main import main


def _error(status, retry_after=0):
	return ApiError(status, "code", "message", retry_after=retry_after)


@pytest.mark.parametrize(
	"error",
	[NetworkError("down"), _error(408), _error(429), _error(500), _error(503), claude.ClaudeNotAnswering("slow")],
)
def test_errors_that_pass_by_themselves(error):
	assert retry.is_transient(error)


@pytest.mark.parametrize(
	"error", [_error(400), _error(401), _error(403), _error(404), claude.ClaudeUnavailable("signed out"), ValueError()]
)
def test_errors_that_do_not(error):
	assert not retry.is_transient(error)


class Clock:
	def __init__(self):
		self.now, self.waits = 0.0, []

	def __call__(self):
		return self.now

	def wait(self, seconds):
		self.waits.append(seconds)
		self.now += seconds


def _fail(error):
	def action():
		raise error

	return action


def test_first_connect_gives_up_after_about_five_minutes():
	clock, said = Clock(), []
	with pytest.raises(NetworkError):
		retry.first_connect(_fail(NetworkError("down")), lambda error, delay: said.append(delay), clock.wait, clock=clock)
	assert 240 <= clock.now <= 300
	assert said == clock.waits
	assert all(0.5 <= wait <= 30 for wait in clock.waits)
	assert clock.waits[0] <= 1 and max(clock.waits) > 10


def test_waits_are_jittered():
	first, second = Clock(), Clock()
	for clock in (first, second):
		with pytest.raises(NetworkError):
			retry.first_connect(_fail(NetworkError("down")), lambda *_: None, clock.wait, clock=clock)
	assert first.waits != second.waits


def test_the_wait_asked_for_by_the_site_is_kept():
	clock, errors = Clock(), [_error(429, retry_after=45)]

	def action():
		if errors:
			raise errors.pop()
		return "done"

	assert retry.first_connect(action, lambda *_: None, clock.wait, clock=clock) == "done"
	assert clock.waits == [45]


def test_permanent_error_is_raised_at_once():
	clock = Clock()
	with pytest.raises(ApiError):
		retry.first_connect(_fail(_error(401)), lambda *_: None, clock.wait, clock=clock)
	assert clock.waits == []


@pytest.fixture
def quick(monkeypatch):
	monkeypatch.setattr(retry, "FIRST_WAIT_SECONDS", 0.02)
	monkeypatch.setattr(connector_module, "FIRST_BACKOFF_SECONDS", 0.02)


@pytest.fixture
def signed_in(site, fake_claude):
	credentials.save(site.url, {"api_key": "huf_sk_secret", "user": "me@example.com"})
	return site


def _connect(site):
	return main(["connect", "claude", "--site", site.url])


@pytest.mark.parametrize("status", [429, 500, 503])
def test_first_connect_survives_a_site_that_is_not_ready(signed_in, quick, status):
	signed_in.fail("/brains/connect", status, status)
	signed_in.disconnected.set()
	assert _connect(signed_in) == 0
	assert signed_in.paths().count("/brains/connect") == 3


def test_login_waits_for_an_unreachable_site(site, home, monkeypatch, quick):
	site.fail("/auth/device/code", 503)
	site.fail("/auth/device/token", 502)
	device_login(site.url, say=lambda *_: None, sleep=lambda _s: None)
	assert site.paths().count("/auth/device/code") == 2
	assert site.url in credentials.load_all()


def test_login_command_signs_in(site, home, capsys):
	assert main(["login", "--site", site.url]) == 0
	assert credentials.load_all()[site.url]["user"] == "me@example.com"
	assert "huf_sk_secret" not in capsys.readouterr().out


def test_connect_that_never_reaches_the_site_ends_with_code_1(home, fake_claude, quick, monkeypatch, capsys):
	monkeypatch.setattr(retry, "GIVE_UP_SECONDS", 0.2)
	credentials.save("http://127.0.0.1:9", {"api_key": "k", "user": "me"})
	assert main(["connect", "claude", "--site", "http://127.0.0.1:9"]) == 1
	assert "did not answer" in capsys.readouterr().err


@pytest.mark.parametrize("path", ["/brains/connect", "/brains/claim"])
@pytest.mark.parametrize(("status", "text"), [(401, "huf login"), (403, "refused")])
def test_a_refused_key_stops_the_connector_with_code_3(signed_in, quick, capsys, path, status, text):
	signed_in.fail(path, status)
	assert _connect(signed_in) == 3
	assert signed_in.paths().count(path) == 1
	shown = capsys.readouterr().err
	assert text in shown and "huf_sk_secret" not in shown and "Traceback" not in shown


@pytest.mark.parametrize("status", [{"loggedIn": False}, {"loggedIn": True, "authMethod": "api_key"}])
def test_claude_without_a_subscription_login_ends_with_code_3(signed_in, fake_claude, capsys, status):
	fake_claude.sign_in(status)
	assert _connect(signed_in) == 3
	assert "claude auth login" in capsys.readouterr().err
	assert signed_in.paths() == []


def test_claude_signed_out_while_running_answers_the_turn_then_stops(site, fake_claude, turn):
	connector = Connector(Client(site.url, "k"), fake_claude.path, say=lambda *_: None)
	ended = []

	def serve():
		try:
			connector.run()
		except claude.ClaudeSignedOut as exc:
			ended.append(str(exc))

	thread = threading.Thread(target=serve)
	thread.start()
	try:
		assert wait_until(lambda: "/brains/claim" in site.paths())
		fake_claude.sign_in({"loggedIn": False})
		site.turns.append(turn)
		assert site.got_result.wait(10)
		thread.join(10)
		assert not thread.is_alive()
	finally:
		connector.stop.set()
		thread.join(10)
	assert site.results[0]["error_code"] == claude.AUTH_REQUIRED
	assert "claude auth login" in ended[0]


@pytest.mark.parametrize("status", [429, 502])
def test_transient_claim_errors_are_retried(signed_in, quick, status):
	signed_in.fail("/brains/claim", status, status)
	signed_in.disconnected.set()
	assert _connect(signed_in) == 0
	assert signed_in.paths().count("/brains/claim") == 3
	assert signed_in.paths().count("/brains/connect") == 1


def test_registering_again_after_sleep_is_retried_too(signed_in, quick):
	signed_in.claim_errors.append("expired")
	signed_in.connects_before_errors = 1
	signed_in.fail("/brains/connect", 503)
	signed_in.disconnected.set()
	assert _connect(signed_in) == 0
	assert signed_in.paths().count("/brains/connect") == 3


def test_claim_backoff_goes_from_1_to_30_seconds(site, fake_claude, monkeypatch):
	connector = Connector(Client(site.url, "k"), fake_claude.path, say=lambda *_: None)
	waits = []

	def wait(seconds):
		waits.append(seconds)
		if len(waits) == 7:
			connector.stop.set()

	monkeypatch.setattr(connector.stop, "wait", wait)
	monkeypatch.setattr(connector, "_claim", _fail(NetworkError("down")))
	connector.run()
	assert waits == [1, 2, 4, 8, 16, 30, 30]


def test_a_claude_that_does_not_answer_is_not_called_signed_out(fake_claude, monkeypatch):
	def slow(*_args, **_kwargs):
		raise subprocess.TimeoutExpired("claude", 30)

	monkeypatch.setattr(claude.subprocess, "run", slow)
	with pytest.raises(claude.ClaudeNotAnswering):
		claude.require_subscription(fake_claude.path)


def test_an_api_key_in_the_shell_changes_nothing(signed_in, fake_claude, turn, monkeypatch):
	"""The stand-in reports an API key login whenever it can see a key, as the real command does."""
	for name in ("ANTHROPIC_API_KEY", "anthropic_api_key", "ANTHROPIC_AUTH_TOKEN"):
		monkeypatch.setenv(name, "sk-ant-secret")
	signed_in.turns.append(turn)
	thread = threading.Timer(0, lambda: (signed_in.got_result.wait(10), signed_in.disconnected.set()))
	thread.start()
	assert _connect(signed_in) == 0
	thread.join()
	assert signed_in.results[0]["status"] == "success"
	assert signed_in.requests[0][1]["auth_method"] == SUBSCRIPTION["authMethod"]
	seen = fake_claude.checks + [call["env"] for call in fake_claude.calls]
	assert {"auth", "--version"} <= {check.get("FAKE_COMMAND") for check in fake_claude.checks}
	assert not [name for env in seen for name in env if "ANTHROPIC" in name.upper()]
	assert "sk-ant-secret" not in json.dumps(seen) + json.dumps([body for _path, body, _headers in signed_in.requests])


def test_exit_codes_are_the_documented_ones():
	assert (main_module.EXIT_ERROR, main_module.EXIT_NEEDS_ATTENTION) == (1, 3)
