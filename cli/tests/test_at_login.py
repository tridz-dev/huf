"""Starting the connector at login: the LaunchAgent, its commands and how the job behaves. launchctl is a fake."""

import json
import os
import plistlib
import sys

import pytest
from huf_cli import at_login, credentials
from huf_cli.local_state import describe
from huf_cli.main import main

KEY = "huf_sk_secret"


@pytest.fixture
def signed_in(site, fake_claude):
	credentials.save(site.url, {"api_key": KEY, "user": "me@example.com"})
	return site.url


def _calls(launchctl):
	log = launchctl / "launchctl.jsonl"
	return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _actions(launchctl):
	return [call[0] for call in _calls(launchctl) if call[0] != "print"]


def test_turning_it_on_installs_and_starts_the_job(signed_in, fake_claude, home, launchctl):
	assert main(["connect", "claude", "--at-login", "--parallel", "3"]) == 0
	path = at_login.plist_path(signed_in)
	assert path.parent == home / "Library" / "LaunchAgents"
	job = plistlib.loads(path.read_bytes())
	assert job["RunAtLoad"] is True
	assert job["KeepAlive"] == {"SuccessfulExit": False}
	assert job["ThrottleInterval"] == 60
	assert job["ProgramArguments"] == [
		sys.executable, "-m", "huf_cli", "connect", "claude", "--site", signed_in, "--parallel", "3", "--started-at-login",
	]  # fmt: skip
	assert os.path.dirname(fake_claude.path) in job["EnvironmentVariables"]["PATH"].split(":")
	assert _actions(launchctl) == ["enable", "bootstrap"]
	assert _calls(launchctl)[-1] == ["bootstrap", f"gui/{os.getuid()}", str(path)]


def test_the_job_holds_no_key(signed_in, monkeypatch, capsys):
	monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
	monkeypatch.setenv("HTTPS_PROXY", "http://me:proxy-secret@proxy")
	monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/elsewhere")
	assert main(["connect", "claude", "--at-login"]) == 0
	path = at_login.plist_path(signed_in)
	assert "secret" not in path.read_text() + capsys.readouterr().out
	assert set(plistlib.loads(path.read_bytes())["EnvironmentVariables"]) == {"PATH", "CLAUDE_CONFIG_DIR"}
	assert path.stat().st_mode & 0o777 == 0o600
	assert at_login.log_path(signed_in).stat().st_mode & 0o777 == 0o600


def test_it_is_never_installed_without_being_asked(signed_in, site, launchctl):
	site.disconnected.set()
	assert main(["connect", "claude"]) == 0
	assert not at_login.plist_path(signed_in).exists()
	assert _calls(launchctl) == []


def test_turning_it_on_again_replaces_the_job(signed_in, launchctl):
	main(["connect", "claude", "--at-login"])
	main(["connect", "claude", "--at-login", "--parallel", "1"])
	assert _actions(launchctl) == ["enable", "bootstrap", "bootout", "enable", "bootstrap"]
	assert "1" in plistlib.loads(at_login.plist_path(signed_in).read_bytes())["ProgramArguments"]


@pytest.mark.parametrize(
	"command", [["disconnect", "--at-login"], ["connect", "claude", "--no-at-login"], ["disconnect", "--forget"]]
)
def test_turning_it_off(signed_in, launchctl, command):
	main(["connect", "claude", "--at-login"])
	assert main(command) == 0
	assert not at_login.plist_path(signed_in).exists()
	assert _actions(launchctl)[-1] == "bootout"


def test_turning_it_off_works_after_the_sign_in_is_gone(signed_in, launchctl):
	main(["connect", "claude", "--at-login"])
	credentials.forget(signed_in)
	assert main(["disconnect", "--at-login", "--site", signed_in]) == 0
	assert at_login.sites() == []


def test_a_plain_disconnect_keeps_it_and_says_so(signed_in, capsys):
	main(["connect", "claude", "--at-login"])
	assert main(["disconnect"]) == 0
	assert at_login.is_on(signed_in)
	assert "huf disconnect --at-login" in capsys.readouterr().out.splitlines()[-1]


def test_status_shows_it(signed_in, launchctl, capsys):
	def shown():
		capsys.readouterr()
		assert main(["status"]) == 0
		return capsys.readouterr().out

	assert "Start at login: off" in shown()
	main(["connect", "claude", "--at-login"])
	assert "Start at login: on\n" in shown()
	next(launchctl.glob("loaded-*")).unlink()
	assert "Start at login: on, from the next login" in shown()


def test_a_refusal_by_macos_leaves_nothing_behind(signed_in, launchctl, capsys):
	(launchctl / "refuse").touch()
	assert main(["connect", "claude", "--at-login"]) == 1
	assert "Domain does not support" in capsys.readouterr().err
	assert not at_login.plist_path(signed_in).exists()


def test_a_claude_that_cannot_be_used_is_reported_before_installing(signed_in, fake_claude, launchctl):
	fake_claude.sign_in({"loggedIn": False})
	assert main(["connect", "claude", "--at-login"]) == 1
	assert not at_login.plist_path(signed_in).exists() and _calls(launchctl) == []


@pytest.mark.parametrize("command", [["connect", "claude", "--at-login"], ["disconnect", "--at-login"]])
def test_other_systems_get_a_clear_message(signed_in, launchctl, monkeypatch, capsys, command):
	monkeypatch.setattr(at_login, "supported", lambda: False)
	assert main(command) == 1
	assert "macOS only" in capsys.readouterr().err
	assert _calls(launchctl) == []


def test_the_job_ends_without_a_failure_when_restarting_cannot_help(signed_in, site):
	"""macOS starts it again after a failure, so only errors that may pass by themselves count as one."""
	command = ["connect", "claude", "--site", signed_in]
	site.fail("/brains/connect", 401, 401)
	assert main(command) == 3
	assert main([*command, "--started-at-login"]) == 0
	assert describe(signed_in).startswith("stopped (needs sign-in)")


def test_the_job_never_asks_for_a_sign_in_code(site, fake_claude):
	assert main(["connect", "claude", "--site", site.url, "--started-at-login"]) == 0
	assert site.requests == []
	assert "--at-login" in describe(site.url) and "needs sign-in" in describe(site.url)


def test_the_job_starts_a_large_log_over(signed_in, site, monkeypatch):
	monkeypatch.setattr(at_login, "MAX_LOG_BYTES", 10)
	at_login.log_path(signed_in).parent.mkdir(parents=True)
	at_login.log_path(signed_in).write_text("x" * 11)
	site.disconnected.set()
	assert main(["connect", "claude", "--started-at-login"]) == 0
	assert at_login.log_path(signed_in).stat().st_size == 0
