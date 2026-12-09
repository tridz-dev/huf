"""Post-apply render wiring: job payload, route choice, live checks. No bench needed."""

# ruff: noqa: S101

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from huf.ai.deskai.quality.render import job


@pytest.fixture
def server(monkeypatch):
	cache = Mock()
	fake = SimpleNamespace(
		cache=lambda: cache, enqueue=Mock(), session=SimpleNamespace(user="a@example.test")
	)
	monkeypatch.setattr(job, "frappe", fake)
	return fake, cache


def test_route_only_from_desk_paths():
	assert job.result_route({"preview_url": "/dev/shop"}) == "/dev/shop"
	assert job.result_route({"route": "/app/shop"}) == "/app/shop"
	assert job.result_route({"route": "https://evil.test/app/x"}) is None
	assert job.result_route({}) is None


def test_enqueue_is_background_after_commit_without_screenshots(server):
	fake, _ = server
	assert job.enqueue_result_render("appr", {"preview_url": "/dev/shop", "pages": []})
	args, kwargs = fake.enqueue.call_args
	assert args == (job.JOB,)
	assert kwargs["enqueue_after_commit"] is True
	assert set(kwargs) == {"queue", "approval_id", "route", "user", "enqueue_after_commit", "timeout"}
	assert kwargs["user"] == "a@example.test"


def test_enqueue_skips_unrenderable_and_swallows_errors(server):
	fake, _ = server
	assert not job.enqueue_result_render("appr", {"status": "queued"})
	fake.enqueue.side_effect = RuntimeError("redis down")
	assert not job.enqueue_result_render("appr", {"route": "/app/x"})


def test_live_findings_flag_4xx_and_390_overflow_only():
	rendered = {
		"http_errors": [{"width": 1440, "status": 404}, {"width": 390, "status": 304}],
		"overflow": [{"width": 1440}, {"width": 390}],
	}
	assert [f["check"] for f in job.live_findings(rendered)] == ["http_error", "mobile_overflow"]


def test_failed_render_is_recorded_not_raised(server, monkeypatch):
	fake, cache = server
	fake.utils = SimpleNamespace(get_url=Mock(side_effect=RuntimeError("x")))
	assert job.run_result_render("appr", "/app/x", "u")["status"] == "failed"
	assert cache.set_value.called


def test_signed_args_and_approval_hash_do_not_carry_screenshots():
	import inspect

	from huf.ai.deskai import action_claims

	assert "screenshot" not in inspect.getsource(action_claims).lower()


def test_session_deleted_even_when_render_fails(server, monkeypatch):
	import frappe.sessions as sessions
	from huf.ai.deskai.quality import render

	fake, cache = server
	fake.utils = SimpleNamespace(get_url=lambda: "http://x.test")
	fake.set_user = Mock()
	monkeypatch.setattr(job, "_storage_state", lambda u, s, d: (d + "/state.json", "SID1"))
	monkeypatch.setattr(render, "render_route", Mock(side_effect=RuntimeError("boom")))
	deleted = Mock()
	monkeypatch.setattr(sessions, "delete_session", deleted)
	assert job.run_result_render("appr", "/app/x", "a@example.test")["status"] == "failed"
	assert deleted.call_args.args[0] == "SID1"


def test_timeout_kills_process_group(monkeypatch, tmp_path):
	import subprocess
	import sys

	from huf.ai.deskai.quality import render

	script = tmp_path / "s.py"
	script.write_text("import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\ntime.sleep(60)\n")
	monkeypatch.setattr(render, "SCRIPT", script)
	killed = []
	orig = render._kill_group
	monkeypatch.setattr(render, "_kill_group", lambda p: (killed.append(p.pid), orig(p)))
	real = subprocess.Popen
	monkeypatch.setattr(
		render.subprocess, "Popen", lambda argv, **kw: real([sys.executable, *argv[1:]], **kw)
	)
	with pytest.raises(subprocess.TimeoutExpired):
		render.render_route("http://x", "/app/x", "", str(tmp_path), timeout=1)
	import os
	import time

	time.sleep(0.3)
	with pytest.raises(ProcessLookupError):
		os.killpg(killed[0], 0)


def _result_fake(server, actor, user, roles=()):
	fake, cache = server
	fake.db = SimpleNamespace(get_value=lambda *a, **k: actor)
	fake.session = SimpleNamespace(user=user)
	fake.get_roles = lambda: list(roles)
	cache.get_value.return_value = {"status": "done"}
	return fake


def test_render_result_owner_and_system_manager_allowed(server):
	_result_fake(server, "a@x.com", "a@x.com")
	assert job.render_result("AP1") == {"status": "done"}
	_result_fake(server, "a@x.com", "admin@x.com", ["System Manager"])
	assert job.render_result("AP1") == {"status": "done"}


def test_render_result_other_user_or_missing_approval_denied(server):
	import frappe

	_result_fake(server, "a@x.com", "b@x.com", ["Desk User"])
	with pytest.raises(frappe.PermissionError):
		job.render_result("AP1")
	_result_fake(server, None, "b@x.com", ["System Manager"])
	with pytest.raises(frappe.PermissionError):
		job.render_result("AP1")
