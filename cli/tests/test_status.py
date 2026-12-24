"""`huf status`: the connector on this computer, Claude's sign-in, the version, and what the site sees."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import huf_cli
import pytest
from conftest import wait_until
from huf_cli import credentials
from huf_cli.local_state import LocalState, describe
from huf_cli.main import main

SITE = "https://huf.example.com"


@pytest.fixture
def state(home):
	record = LocalState(SITE)
	yield record
	record.close()


def test_never_started(home):
	assert describe(SITE) == "not running"


def test_connected(state):
	state.start()
	assert describe(SITE) == "starting"
	state.connected()
	assert re.fullmatch(r"connected since .+", describe(SITE))


def test_retrying_shows_the_reason_and_the_next_attempt(state):
	state.start()
	state.retrying("The site did not answer", 90)
	at = time.strftime("%H:%M", time.localtime(time.time() + 90))
	shown = describe(SITE)
	assert shown.startswith("retrying: The site did not answer. Next attempt at ") and at in shown


def test_stopped_with_and_without_a_needed_sign_in(state):
	state.start()
	state.stopped("The connector was disconnected.")
	assert describe(SITE) == "stopped: The connector was disconnected."
	state.stopped("Claude is not signed in.", needs_sign_in=True)
	assert describe(SITE) == "stopped (needs sign-in): Claude is not signed in."


def test_a_connector_that_was_killed_is_not_shown_as_connected(state):
	state.start()
	state.connected()
	state.close()
	assert describe(SITE) == "stopped: it ended without a message."


def test_a_replaced_connector_does_not_overwrite_the_new_one(state):
	state.start()
	state.connected()
	newer = LocalState(SITE)
	newer.start()
	newer.connected()
	state.stopped("Another connector took over for your account.")
	assert describe(SITE).startswith("connected")
	newer.close()


def test_a_failed_second_start_does_not_hide_the_running_connector(state):
	state.start()
	state.connected()
	second = LocalState(SITE)
	second.start()
	second.stopped("Claude is not signed in.", needs_sign_in=True)
	second.close()
	assert describe(SITE).startswith("connected")


def test_state_file_is_private(state):
	state.start()
	assert state.path.stat().st_mode & 0o777 == 0o600
	assert state.path.parent.stat().st_mode & 0o777 == 0o700


def test_an_unwritable_state_folder_does_not_stop_the_connector(home):
	(home / ".local").write_text("in the way")
	record = LocalState(SITE)
	record.start()
	record.connected()
	record.close()
	assert describe(SITE) == "not running"


def test_status_command(site, fake_claude, capsys):
	credentials.save(site.url, {"api_key": "huf_sk_secret", "user": "me@example.com"})
	site.brain = {"online": True, "label": "old-mac", "connector_version": "0.0.9"}
	record = LocalState(site.url)
	record.start()
	record.retrying("The site is busy", 60)
	assert main(["status"]) == 0
	record.close()
	shown = capsys.readouterr().out
	assert f"huf {huf_cli.__version__}" in shown
	assert "sign-in method: claude.ai" in shown
	assert "retrying: The site is busy" in shown
	assert "online on old-mac, version 0.0.9" in shown
	assert "huf_sk_secret" not in shown


def test_status_names_the_method_of_a_login_that_cannot_be_used(home, fake_claude, capsys):
	fake_claude.sign_in({"loggedIn": True, "authMethod": "api_key"})
	assert main(["status"]) == 0
	assert "sign-in method: api_key" in capsys.readouterr().out


def test_status_shows_a_connector_that_is_still_waiting_to_sign_in(home, fake_claude, capsys):
	record = LocalState(SITE)
	record.start()
	record.retrying("The site did not answer", 60)
	assert main(["status"]) == 0
	record.close()
	shown = capsys.readouterr().out
	assert SITE in shown and "retrying" in shown and "not signed in" in shown


def test_the_real_process_reports_its_state(site, fake_claude, home):
	credentials.save(site.url, {"api_key": "k", "user": "me@example.com"})
	process = subprocess.Popen(
		[sys.executable, "-m", "huf_cli", "connect", "claude", "--site", site.url],
		cwd=Path(huf_cli.__file__).parents[1], env=os.environ.copy(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
	)  # fmt: skip
	try:
		assert wait_until(lambda: describe(site.url).startswith("connected"))
		process.send_signal(signal.SIGTERM)
		process.communicate(timeout=15)
	finally:
		process.kill()
	assert process.returncode == 0
	assert describe(site.url) == "stopped: Stopped on this computer."


def test_connect_reports_this_version(site, fake_claude):
	credentials.save(site.url, {"api_key": "k", "user": "me@example.com"})
	site.disconnected.set()
	assert main(["connect", "claude", "--site", site.url]) == 0
	assert site.requests[0][1]["connector_version"] == huf_cli.__version__
