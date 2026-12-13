import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.deskai.tools import pattern_choice as pc


def _result(value="board", confidence=0.9, status="success", latency=420.0):
	answer = SimpleNamespace(value=value, confidence=confidence)
	response = SimpleNamespace(
		status=SimpleNamespace(value=status),
		answers={pc.QUESTION_ID: answer},
		latency_ms=latency,
		usage=SimpleNamespace(input_tokens=410, output_tokens=62),
	)
	return SimpleNamespace(response=response, decision_call="DC-1")


def _on():
	return patch.object(frappe, "conf", {pc.FLAG: 1}, create=True)


def test_flag_off_makes_no_call():
	with patch.object(frappe, "conf", {}, create=True), patch.object(pc, "_decide") as d:
		assert pc.jev_pick("dg", "loans") is None
		assert pc.shadow_compare("dg", "loans", "board") is None
		pc.observe_llm_pick("p", "loans", "board")
	d.assert_not_called()


def test_error_timeout_low_confidence_are_noops():
	with _on():
		with patch.object(pc, "_decide", side_effect=RuntimeError("boom")):
			assert pc.jev_pick("dg", "x") is None
		with patch.object(pc, "_decide", return_value=_result(latency=1600.0)):
			assert pc.jev_pick("dg", "x") is None
		with patch.object(pc, "_decide", return_value=_result(confidence=0.2)):
			assert pc.jev_pick("dg", "x") is None
		with patch.object(pc, "_decide", return_value=_result(status="timeout")):
			assert pc.jev_pick("dg", "x") is None
		with patch.object(pc, "_decide", return_value=SimpleNamespace(response=None)):
			assert pc.jev_pick("dg", "x") is None


def test_names_restricted_to_registry():
	from huf.ai.deskai.studio_authoring.patterns import REGISTRY

	assert {o["id"] for o in pc.policy_definition()["questions"][0]["options"]} == set(REGISTRY)
	with _on(), patch.object(pc, "_decide", return_value=_result(value="carousel")):
		assert pc.jev_pick("dg", "x") is None
	with _on(), patch.object(pc, "_decide", return_value=_result(value="entry")):
		assert pc.jev_pick("dg", "x")["pick"] == "entry"


def test_policy_definition_declares_confidence_and_validates():
	from huf.ai.decision.policy import validate_policy_data

	definition = pc.policy_definition()
	assert definition["minimum_confidence"] == pc.MIN_CONFIDENCE
	validate_policy_data(definition)


def test_logging_shape_and_summary(tmp_path):
	log = tmp_path / "log.jsonl"
	with _on(), patch.object(pc, "_log_path", return_value=str(log)):
		with patch.object(pc, "_decide", return_value=_result(value="board")):
			rec = pc.shadow_compare("dg", "track tasks", "board")
		with patch.object(pc, "_decide", return_value=_result(value="entry")):
			pc.shadow_compare("dg", "add loan", "work_queue")
		with patch.object(pc, "_decide", side_effect=RuntimeError):
			assert pc.shadow_compare("dg", "z", "board") is None
		s = pc.summary()
	assert {
		"llm_pick",
		"pick",
		"agree",
		"confidence",
		"latency_ms",
		"input_tokens",
		"output_tokens",
		"decision_call",
	} <= set(rec)
	assert rec["agree"] is True and len(log.read_text().splitlines()) == 2
	assert json.loads(log.read_text().splitlines()[1])["agree"] is False
	assert s["compared"] == 2 and s["agreement_rate"] == 0.5 and s["input_tokens"] == 820


def test_summary_empty(tmp_path):
	with patch.object(pc, "_log_path", return_value=str(tmp_path / "none.jsonl")):
		assert pc.summary()["agreement_rate"] is None


def test_observe_enqueues_only_when_on():
	with (
		_on(),
		patch("huf.ai.deskai.tools.design_context.build_digest", return_value="dg"),
		patch.object(frappe, "enqueue") as enq,
	):
		pc.observe_llm_pick("p", "t", "board")
		pc.observe_llm_pick("p", "t", "carousel")
	assert enq.call_count == 1


def test_decide_provisions_policy_and_skips_when_unavailable():
	with (
		patch.object(pc, "ensure_policy", return_value=None),
		patch("huf.ai.decision.service.run_policy") as run,
	):
		assert pc._decide("dg", "x") is None
	run.assert_not_called()
	with (
		patch.object(pc, "ensure_policy", return_value="deskai-pattern-choice"),
		patch("huf.ai.decision.service.run_policy", return_value="R") as run,
	):
		assert pc._decide("dg", "x") == "R"
	assert run.call_args.args[0] == "deskai-pattern-choice"
