# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Resume across a foreach: stored visits replay in order, only the remaining items execute (F12)."""

from __future__ import annotations

import json

from huf.ai.graph import procedure_runtime as rt

from .test_run_reinvocation import World


def _foreach_graph():
	return {
		"schema_version": "1.0.0", "profile": "procedure", "entry": "loop",
		"contract": {
			"input_schema": {}, "output_schema": {}, "applies_when": [],
			"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
			"limits": {"max_nodes": 50, "max_writes": 10, "max_external_calls": 20, "fail_closed": True},
		},
		"nodes": [
			{"id": "loop", "type": "foreach", "next": "out", "config": {
				"items": {"$from": "input.rows"}, "body": ["b1"], "max_iterations": 10,
				"on_item_error": "fail", "collect": {"$from": "b1"}}},
			{"id": "b1", "type": "tool.call", "config": {"tool_id": "read_thing", "input": {"v": {"$from": "foreach.item"}}}},
			{"id": "out", "type": "output", "config": {"value": {"$from": "loop"}}},
		],
	}


def _world(monkeypatch):
	w = World(monkeypatch, _foreach_graph())
	w.run.input_payload = json.dumps({"rows": [1, 2, 3]})
	return w


def test_foreach_fresh_run_visits_every_item(monkeypatch):
	w = _world(monkeypatch)
	out = w.go()
	assert out.status == rt.ProcedureOutcome.SUCCESS and w.calls == ["read_thing"] * 3


def test_resume_mid_foreach_replays_done_visits_and_runs_only_the_rest(monkeypatch):
	w = _world(monkeypatch)
	w.go()
	# simulate a crash after item 2: drop the third body visit and everything after, reopen the run
	body_rows = [s for s in w.run.steps if s.node_id == "b1"]
	assert len(body_rows) == 3
	last = body_rows[-1]
	cut = next(i for i, s in enumerate(w.run.steps) if s is last)  # identity: rows compare equal by value
	w.run.steps = w.run.steps[:cut]
	w.run.status = "Running"
	w.run.output_payload = None
	before = len(w.calls)
	out = w.go()
	assert out.status == rt.ProcedureOutcome.SUCCESS
	assert len(w.calls) - before == 1  # only the missing third item executed again
	assert [s.node_id for s in w.run.steps].count("b1") == 3
