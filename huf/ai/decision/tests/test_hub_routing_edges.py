"""Edge cases for Hub routing: candidates, hallucinated routes, bad payloads, stub backend."""

import unittest
from types import SimpleNamespace

from huf.ai.decision.hub_routing import get_routeable_agents, resolve_hub_route
from huf.ai.decision.hub_service import route_request
from huf.ai.decision.types import (
	DecisionAnswer,
	DecisionIdentity,
	DecisionPolicy,
	DecisionRequest,
	DecisionResponse,
	DecisionStatus,
	Option,
	Question,
	QuestionKind,
	StateBinding,
)


def agents(*names):
	return [SimpleNamespace(name=n) for n in names]


def answer_response(value, status=DecisionStatus.SUCCESS, **kw):
	answers = {} if value is None else {"agent": DecisionAnswer("agent", QuestionKind.SELECT, value)}
	return DecisionResponse(status=status, identity=DecisionIdentity(), answers=answers, **kw)


class StubRuntime:
	"""Returns a canned response and records the request it was given."""

	def __init__(self, response):
		self.response, self.request = response, None

	def evaluate(self, request, backend):
		self.request = request
		return self.response


def request():
	policy = DecisionPolicy(
		policy_id="hub",
		questions=(Question("agent", QuestionKind.SELECT, "Choose an Agent", (Option("placeholder"),)),),
		state_bindings=(StateBinding("request", "$"),),
	)
	return DecisionRequest(policy=policy, state="billing issue")


class TestCandidates(unittest.TestCase):
	def test_empty_and_garbage_names_dropped(self):
		items = [SimpleNamespace(name=""), SimpleNamespace(name="  "), SimpleNamespace(name=None), SimpleNamespace(name=5), SimpleNamespace()]
		self.assertEqual(get_routeable_agents(items), ())
		self.assertEqual(get_routeable_agents([]), ())

	def test_case_variants_are_distinct_not_merged(self):
		self.assertEqual([c.agent_name for c in get_routeable_agents(agents("Billing", "billing"))], ["Billing", "billing"])

	def test_exact_duplicates_dedup_first_display_name_wins(self):
		items = [SimpleNamespace(name="a", agent_name="First"), SimpleNamespace(name="a", agent_name="Second")]
		result = get_routeable_agents(items)
		self.assertEqual([(c.agent_name, c.display_name) for c in result], [("a", "First")])

	def test_order_preserved_and_generator_input(self):
		names = ["z", "m", "a", "m"]
		self.assertEqual([c.agent_name for c in get_routeable_agents(iter(agents(*names)))], ["z", "m", "a"])

	def test_falls_back_to_agent_name_attribute(self):
		result = get_routeable_agents([SimpleNamespace(agent_name="only-label")])
		self.assertEqual(result[0].agent_name, "only-label")

	def test_unicode_and_long_names(self):
		long = "x" * 5000
		result = get_routeable_agents(agents("Facturación", "請求", long))
		self.assertEqual(len(result), 3)


class TestResolve(unittest.TestCase):
	def setUp(self):
		self.cands = get_routeable_agents(agents("billing", "support"))

	def test_valid_selection(self):
		self.assertEqual(resolve_hub_route(answer_response("support"), self.cands), {"route": "support", "reason": "agent_selected"})

	def test_hallucinated_or_case_variant_name_clarifies(self):
		for value in ("Billing", "billing ", "refunds", ""):
			with self.subTest(value=value):
				self.assertEqual(resolve_hub_route(answer_response(value), self.cands)["route"], "clarify")

	def test_no_answers_clarifies(self):
		self.assertEqual(resolve_hub_route(answer_response(None), self.cands), {"route": "clarify", "reason": "invalid_or_missing_agent"})

	def test_non_string_value_clarifies(self):
		resp = DecisionResponse(status=DecisionStatus.SUCCESS, identity=DecisionIdentity(), answers={"agent": DecisionAnswer("agent", QuestionKind.JUDGE, 0.5)})
		self.assertEqual(resolve_hub_route(resp, self.cands)["route"], "clarify")

	def test_empty_candidates_clarifies(self):
		self.assertEqual(resolve_hub_route(answer_response("billing"), ())["route"], "clarify")

	def test_every_failure_status_clarifies_with_reason(self):
		for status in DecisionStatus:
			if status == DecisionStatus.SUCCESS:
				continue
			with self.subTest(status=status):
				out = resolve_hub_route(answer_response("billing", status=status, error_code=f"e_{status.value}"), self.cands)
				self.assertEqual(out, {"route": "clarify", "reason": f"e_{status.value}"})

	def test_failure_without_error_code_has_default_reason(self):
		out = resolve_hub_route(answer_response("billing", status=DecisionStatus.TIMEOUT), self.cands)
		self.assertEqual(out["reason"], "decision_failed")

	def test_custom_uncertain_route(self):
		out = resolve_hub_route(answer_response("nope"), self.cands, uncertain_route="human")
		self.assertEqual(out["route"], "human")

	def test_first_answer_is_used_when_several(self):
		resp = DecisionResponse(status=DecisionStatus.SUCCESS, identity=DecisionIdentity(), answers={
			"a": DecisionAnswer("a", QuestionKind.SELECT, "support"),
			"b": DecisionAnswer("b", QuestionKind.SELECT, "billing"),
		})
		self.assertEqual(resolve_hub_route(resp, self.cands)["route"], "support")


class TestRouteRequest(unittest.TestCase):
	def test_no_authorized_agents_is_no_match_without_calling_runtime(self):
		rt = StubRuntime(answer_response("x"))
		route, response = route_request(rt, request(), object(), [])
		self.assertEqual(route, {"route": "no-match", "reason": "no_authorized_agents"})
		self.assertIsNone(response)
		self.assertIsNone(rt.request)

	def test_options_replaced_by_authorized_agents_only(self):
		rt = StubRuntime(answer_response("billing"))
		route_request(rt, request(), object(), agents("billing", "billing", "support"))
		options = rt.request.policy.questions[0].options
		self.assertEqual([o.value if hasattr(o, "value") else o.id for o in options], ["billing", "support"])
		self.assertEqual(len(rt.request.candidates), 2)

	def test_backend_choosing_unauthorized_agent_is_blocked(self):
		rt = StubRuntime(answer_response("admin-agent"))
		route, _ = route_request(rt, request(), object(), agents("billing"))
		self.assertEqual(route["route"], "clarify")

	def test_failed_backend_clarifies_and_returns_response(self):
		rt = StubRuntime(answer_response(None, status=DecisionStatus.UNAVAILABLE, error_code="backend_down"))
		route, response = route_request(rt, request(), object(), agents("billing"))
		self.assertEqual(route, {"route": "clarify", "reason": "backend_down"})
		self.assertEqual(response.status, DecisionStatus.UNAVAILABLE)

	def test_unicode_and_very_long_request_text(self):
		for text in ("¿Dónde está mi factura? 請求書", "x" * 200_000):
			with self.subTest(n=len(text)):
				req = request()
				req = DecisionRequest(policy=req.policy, state=text)
				rt = StubRuntime(answer_response("billing"))
				route, _ = route_request(rt, req, object(), agents("billing"))
				self.assertEqual(route["route"], "billing")

	def test_deterministic_with_fake_backend_repeat(self):
		from huf.ai.decision.backends.fake import FakeDecisionBackend
		from huf.ai.decision.runtime import DecisionRuntime

		seen = {
			route_request(DecisionRuntime(), request(), FakeDecisionBackend(), agents("billing", "support"))[0]["route"]
			for _ in range(5)
		}
		self.assertEqual(len(seen), 1)


if __name__ == "__main__":
	unittest.main()
