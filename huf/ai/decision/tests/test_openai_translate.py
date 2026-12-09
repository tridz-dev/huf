"""System One <-> OpenAI decisions translation (pure)."""

import unittest

from huf.ai.decision.transports.base import TransportProtocolError
from huf.ai.decision.transports.openai_translate import openai_to_systemone, systemone_question_types, systemone_to_openai
from huf.ai.decision.tests._transport_helpers import OPENAI_RESPONSE, SYSTEMONE_PAYLOAD


class TestRequest(unittest.TestCase):
	def test_all_question_types(self):
		body = systemone_to_openai(SYSTEMONE_PAYLOAD)
		self.assertEqual(body["model"], "m-1")
		self.assertEqual(body["input"], SYSTEMONE_PAYLOAD["state"])
		by_name = {q["name"]: q for q in body["questions"]}
		self.assertEqual([q["name"] for q in body["questions"]], ["urgent", "dept", "anger"])
		self.assertEqual(by_name["urgent"]["type"], "predicate")
		self.assertEqual(by_name["dept"]["type"], "choice")
		self.assertEqual([c["value"] for c in by_name["dept"]["choices"]], ["returns", "shipping"])
		self.assertEqual(by_name["anger"]["type"], "score")
		self.assertEqual([l["description"] for l in by_name["anger"]["levels"]], ["Calm", "Angry"])

	def test_box_and_unknown(self):
		body = systemone_to_openai({"model": "m", "state": "s", "questions": {"b": {"type": "box", "instructions": "where"}}})
		self.assertEqual(body["questions"][0]["type"], "box")
		with self.assertRaises(TransportProtocolError):
			systemone_to_openai({"questions": {"x": {"type": "weird"}}})
		self.assertEqual(systemone_question_types(), {"noul", "choice", "score", "box"})


class TestResponse(unittest.TestCase):
	def test_all_types_and_usage(self):
		out = openai_to_systemone(OPENAI_RESPONSE, SYSTEMONE_PAYLOAD)
		self.assertEqual(out["answers"]["urgent"], {"noul": 0.9})
		self.assertEqual(out["answers"]["dept"]["choice"], "shipping")
		self.assertEqual(out["answers"]["dept"]["probabilities"], {"shipping": 0.8, "returns": 0.2})
		self.assertEqual(out["answers"]["anger"], {"score": 1.0, "confidence": 0.7})
		self.assertEqual(out["usage"], {"input_tokens": 12, "output_tokens": 3})

	def test_score_probabilities_list(self):
		answers = [dict(a) for a in OPENAI_RESPONSE["answers"]]
		answers[2]["probabilities"] = [{"value": 0, "label": "0", "probability": 0.3}, {"value": 1, "label": "1", "probability": 0.7}]
		out = openai_to_systemone({"answers": answers}, SYSTEMONE_PAYLOAD)
		self.assertEqual(out["answers"]["anger"]["probabilities"], {"0": 0.3, "1": 0.7})

	def test_box_passthrough(self):
		payload = {"questions": {"b": {"type": "box"}}}
		body = {"answers": [{"name": "b", "type": "box", "box": [1, 2, 3, 4]}]}
		self.assertEqual(openai_to_systemone(body, payload)["answers"]["b"], {"box": [1, 2, 3, 4]})

	def test_failures(self):
		answers = OPENAI_RESPONSE["answers"]
		cases = {
			"no answers": {},
			"empty": {"answers": []},
			"missing one": {"answers": answers[:2]},
			"unknown name": {"answers": answers + [{"name": "zzz", "type": "choice", "choice": "a"}]},
			"type mismatch": {"answers": [{**answers[0], "type": "choice"}] + answers[1:]},
			"bad value": {"answers": [{**answers[0], "probability": "high"}] + answers[1:]},
			"not object": {"answers": ["x"]},
		}
		for label, body in cases.items():
			with self.assertRaises(TransportProtocolError, msg=label):
				openai_to_systemone(body, SYSTEMONE_PAYLOAD)

	def test_round_trip_structure(self):
		request = systemone_to_openai(SYSTEMONE_PAYLOAD)
		answers = [{"name": q["name"], "type": q["type"], "probability": 0.5, "choice": "returns", "score": 0} for q in request["questions"]]
		out = openai_to_systemone({"answers": answers}, SYSTEMONE_PAYLOAD)
		self.assertEqual(set(out["answers"]), {"urgent", "dept", "anger"})
