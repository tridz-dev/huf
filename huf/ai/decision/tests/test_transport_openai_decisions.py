"""OpenAI decisions transport on a fake HTTP layer, including the Jev backend end to end."""

import unittest

from huf.ai.decision.backends.jev import SystemOneBackend
from huf.ai.decision.transports.openai_decisions_http import OpenAIDecisionsTransport
from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.types import (
	CandidateSource, DecisionIdentity, DecisionPolicy, DecisionRequest, DecisionStatus, Option, Question, QuestionKind, StateBinding,
)
from huf.ai.decision.tests._transport_helpers import (
	OPENAI_RESPONSE, SECRET, SYSTEMONE_PAYLOAD, FakeOpener, deployment, patched_provider, provider,
)


def make(opener, **dep):
	with patched_provider(provider()):
		return OpenAIDecisionsTransport.from_deployment(
			deployment(wire_protocol="openai_decisions", **dep), timeout=5.0, opener=opener, sleep=lambda s: None
		)


class TestWire(unittest.TestCase):
	def test_request_on_the_wire(self):
		opener = FakeOpener((200, OPENAI_RESPONSE))
		status, body = make(opener)(SYSTEMONE_PAYLOAD)
		self.assertEqual(status, 200)
		self.assertEqual(opener.requests[0].full_url, "https://api.example.com/v1/decisions")
		self.assertEqual(opener.last_headers["authorization"], f"Bearer {SECRET}")
		sent = opener.last_body
		self.assertEqual(sent["input"], SYSTEMONE_PAYLOAD["state"])
		self.assertEqual(sent["questions"][0], {"name": "urgent", "type": "predicate", "instructions": "Urgent?"})
		self.assertEqual(body["answers"]["urgent"], {"noul": 0.9})

	def test_model_field_option(self):
		opener = FakeOpener((200, OPENAI_RESPONSE))
		make(opener, transport_config_json='{"model_field": "deployment"}')(SYSTEMONE_PAYLOAD)
		self.assertEqual(opener.last_body["deployment"], "m-1")
		self.assertNotIn("model", opener.last_body)

	def test_bad_body_is_2xx_empty(self):
		self.assertEqual(make(FakeOpener((200, {"answers": []})))(SYSTEMONE_PAYLOAD), (200, {}))

	def test_status_passthrough(self):
		for code in (401, 429, 503):
			self.assertEqual(make(FakeOpener((code, {})))(SYSTEMONE_PAYLOAD), (code, {"error_summary": f"HTTP {code}"}))


class TestWithBackend(unittest.TestCase):
	QUESTIONS = (
		Question("urgent", QuestionKind.JUDGE, "Urgent?"),
		Question("dept", QuestionKind.SELECT, "Team?", (Option("returns", "Refunds"), Option("shipping", "Delays"))),
		Question("anger", QuestionKind.SCORE, "How angry?", (Option("calm", "Calm"), Option("angry", "Angry"))),
	)

	def evaluate(self, opener):
		policy = DecisionPolicy(policy_id="p", questions=self.QUESTIONS, state_bindings=(StateBinding("request", "$"),))
		request = DecisionRequest(policy=policy, state="late order", candidate_source=CandidateSource.POLICY_OPTIONS)
		backend = SystemOneBackend(transport=make(opener), identity=DecisionIdentity(model_class="System One", model_family="Jev", provider_model_id="m-1"))
		return DecisionRuntime().evaluate(request, backend)

	def test_success(self):
		response = self.evaluate(FakeOpener((200, OPENAI_RESPONSE)))
		self.assertEqual(response.status, DecisionStatus.SUCCESS)
		self.assertEqual(response.answers["dept"].value, "shipping")
		self.assertEqual(response.answers["anger"].value, "angry")
		self.assertEqual(response.usage.input_tokens, 12)

	def test_error_statuses(self):
		self.assertEqual(self.evaluate(FakeOpener((401, {}))).status, DecisionStatus.AUTHENTICATION_FAILED)
		self.assertEqual(self.evaluate(FakeOpener((429, {}))).status, DecisionStatus.RATE_LIMITED)
		self.assertEqual(self.evaluate(FakeOpener((503, {}))).status, DecisionStatus.UNAVAILABLE)
		self.assertEqual(self.evaluate(FakeOpener(TimeoutError())).status, DecisionStatus.TIMEOUT)

	def test_malformed_body_is_invalid_response(self):
		self.assertEqual(self.evaluate(FakeOpener((200, {"answers": [{"name": "zzz"}]}))).status, DecisionStatus.INVALID_RESPONSE)
