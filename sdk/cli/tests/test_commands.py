import json

import pytest
from helpers import err, ok, sse


def test_agents_list_golden(cli):
    r = cli(["agents", "list"], ok({"items": [{"id": "a1", "name": "Alpha"}], "limit": 20}))
    assert r.exit_code == 0
    assert r.json() == {"items": [{"id": "a1", "name": "Alpha"}], "limit": 20}
    req = r.requests[0]
    assert req.url.path == "/huf/api/v1/agents" and req.headers["x-huf-api-key"] == "KEY"


def test_agents_get_and_not_found(cli):
    assert cli(["agents", "get", "a1"], ok({"id": "a1", "name": "Alpha"})).json()["name"] == "Alpha"
    r = cli(["agents", "get", "zz"], err(404, "not_found", "no such agent"))
    assert r.exit_code == 4
    assert json.loads(r.stderr)["error"]["code"] == "not_found"


def test_agent_id_cannot_alter_route(cli):
    r = cli(["agents", "get", "a/../x"], ok({"id": "x"}))
    assert "/agents/a%2F..%2Fx" in str(r.requests[0].url)


def test_conversations(cli):
    assert (
        cli(["conversations", "list", "--agent", "a1"], ok({"items": []})).requests[0].url.params["agent_id"]
        == "a1"
    )
    r = cli(
        ["conversations", "create", "a1", "--title", "T"],
        ok({"id": "c1", "agent_id": "a1", "title": "T"}, 201),
    )
    assert r.json()["id"] == "c1"
    assert json.loads(r.requests[0].content) == {"agent_id": "a1", "title": "T"}
    assert cli(["conversations", "get", "c1"], ok({"id": "c1"})).json() == {"id": "c1"}
    m = cli(
        ["conversations", "messages", "c1"], ok({"items": [{"id": "m1", "role": "user", "content": "hi"}]})
    )
    assert m.json()["items"][0]["content"] == "hi"


def test_runs_list_filters_and_all(cli):
    r = cli(
        ["runs", "list", "--status", "failed", "--limit", "2"],
        ok({"items": [{"id": "r1", "status": "failed"}]}),
    )
    q = r.requests[0].url.params
    assert q["status"] == "failed" and q["limit"] == "2"
    r = cli(
        ["runs", "list", "--all"],
        ok({"items": [{"id": "r1"}], "next_cursor": "c"}),
        ok({"items": [{"id": "r2"}]}),
    )
    assert [i["id"] for i in r.json()["items"]] == ["r1", "r2"]
    assert r.requests[1].url.params["cursor"] == "c"


def test_runs_get_and_events(cli):
    assert cli(["runs", "get", "r1"], ok({"id": "r1", "status": "completed"})).json()["status"] == "completed"
    ev = cli(
        ["runs", "events", "r1", "--after", "e1"],
        ok({"items": [{"id": "e2", "type": "run.completed", "data": {}}], "terminal": True}),
    )
    assert ev.json()["terminal"] is True and ev.requests[0].url.params["after"] == "e1"


def test_runs_events_follow(cli):
    r = cli(
        ["runs", "events", "r1", "--follow"],
        sse({"type": "message.delta", "delta": "a"}, {"type": "run.completed", "output": "a"}),
    )
    assert r.exit_code == 0 and [e["type"] for e in r.lines()] == ["message.delta", "run.completed"]


def test_run_sync_and_exit_codes(cli):
    r = cli(["run", "a1", "-i", "hello"], ok({"id": "r1", "status": "completed", "output": "hi"}))
    assert r.exit_code == 0 and r.json()["output"] == "hi"
    body = json.loads(r.requests[0].content)
    assert body["agent_id"] == "a1" and body["input"] == "hello" and body["stream"] is False
    assert r.requests[0].headers["idempotency-key"]
    assert cli(["run", "a1", "-i", "x"], ok({"id": "r1", "status": "failed"})).exit_code == 9
    assert cli(["run", "a1", "-i", "x"], ok({"id": "r1", "status": "requires_action"})).exit_code == 10
    assert cli(["run", "a1", "-i", "x"], ok({"id": "r1", "status": "queued"})).exit_code == 0


def test_run_requires_input_reads_stdin(cli):
    assert cli(["run", "a1", "-i", "  "], ok({})).exit_code == 2
    r = cli(["run", "a1", "-i", "-"], ok({"id": "r", "status": "completed"}), input="from stdin")
    assert json.loads(r.requests[0].content)["input"] == "from stdin"


def test_run_wait_polls_until_done(cli):
    r = cli(
        ["run", "a1", "-i", "x", "--wait"],
        ok({"id": "r1", "status": "queued"}),
        ok({"id": "r1", "status": "running"}),
        ok({"id": "r1", "status": "completed", "output": "done"}),
    )
    assert r.exit_code == 0 and r.json()["output"] == "done" and len(r.requests) == 3


def test_run_wait_timeout_exit_7(cli):
    r = cli(
        ["--timeout", "0", "run", "a1", "-i", "x", "--wait"],
        ok({"id": "r1", "status": "queued"}),
        ok({"id": "r1", "status": "running"}),
    )
    assert r.exit_code == 7


def test_run_wait_unmet_approval_exit_10(cli):
    r = cli(
        ["run", "a1", "-i", "x", "--wait"],
        ok({"id": "r1", "status": "queued"}),
        ok({"id": "r1", "status": "requires_action"}),
    )
    assert r.exit_code == 10


def test_run_stream_ndjson(cli):
    r = cli(
        ["run", "a1", "-i", "x", "--stream"],
        sse(
            {"type": "run.started", "run_id": "r1"},
            {"type": "message.delta", "delta": "he"},
            {"type": "response.completed", "output": "he"},
        ),
    )
    assert r.exit_code == 0
    assert [e["type"] for e in r.lines()] == ["run.started", "message.delta", "response.completed"]
    assert json.loads(r.requests[0].content)["stream"] is True


def test_run_stream_failure_exit_9(cli):
    r = cli(
        ["run", "a1", "-i", "x", "--stream"],
        sse({"type": "message.delta", "delta": "a"}, {"type": "response.failed", "message": "bad"}),
    )
    assert r.exit_code == 9


def test_run_stream_approval_exit_10(cli):
    r = cli(["run", "a1", "-i", "x", "--stream"], sse({"type": "approval.required", "run_id": "r1"}))
    assert r.exit_code == 10


def test_resume_and_cancel(cli):
    r = cli(
        ["resume", "r1", "--decision", "approve", "--approval-id", "ap1"],
        ok({"id": "r1", "status": "running"}),
    )
    assert r.exit_code == 0 and r.requests[0].url.path.endswith("/runs/r1/resume")
    assert json.loads(r.requests[0].content) == {"decision": "approve", "approval_id": "ap1"}
    assert cli(["resume", "r1"], ok({})).exit_code == 2
    assert cli(["resume", "r1", "--decision", "maybe"], ok({})).exit_code == 2
    assert cli(["--yes", "cancel", "r1"], ok({"id": "r1", "status": "cancelled"})).exit_code == 0


def test_cancel_requires_yes_when_non_interactive(cli):
    r = cli(["cancel", "r1"], ok({}))
    assert r.exit_code == 2 and not any(q.method == "POST" for q in r.requests)


@pytest.mark.parametrize(
    "status,code,exit_",
    [
        (401, "unauthorized", 3),
        (403, "forbidden", 3),
        (404, "not_found", 4),
        (422, "invalid", 5),
        (400, "bad", 5),
        (409, "conflict", 6),
        (429, "rate_limited", 8),
        (500, "server_error", 1),
    ],
)
def test_exit_code_table(cli, status, code, exit_):
    r = cli(["agents", "list"], err(status, code, headers={"Retry-After": "0"}))
    assert r.exit_code == exit_, r.stderr


def test_dry_run_prints_request_and_hides_key(cli):
    r = cli(["--dry-run", "run", "a1", "-i", "hello"], ok({}))
    assert r.exit_code == 0 and r.requests == []
    out = r.json()
    assert out["dry_run"] and out["method"] == "POST" and out["body"]["input"] == "hello"
    assert out["headers"]["x-huf-api-key"] == "***" and "KEY" not in r.stdout


def test_not_logged_in_exit_3(cli):
    r = cli(["agents", "list"], ok({}), authed=False)
    assert r.exit_code == 3 and json.loads(r.stderr)["error"]["code"] == "no_site"


def test_unknown_command_usage_exit_2(cli):
    assert cli(["bogus"]).exit_code == 2
