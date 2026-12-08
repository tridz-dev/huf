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
