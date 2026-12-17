"""DeskAI steering queue, round-boundary injection, plan-first gate and intent detector."""

# ruff: noqa: S101, SLF001

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai import steer
from huf.ai.deskai.modes import plan_gate
from huf.ai.deskai.tools import session

class PermissionDenied(Exception):
	pass


class Invalid(Exception):
	pass


class NotSignedIn(Exception):
	pass


OWNER = "owner@example.test"
OTHER = "other@example.test"
RUN = "RUN-1"
CONV = "CONV-1"
OTHER_RUN = "RUN-2"
OTHER_CONV = "CONV-2"  # a non-DeskAI (plain chat) conversation owned by the same user


class FakeCache:
	def __init__(self):
		self.values, self.lists = {}, {}

	def set_value(self, key, value, expires_in_sec=None):
		self.values[key] = value

	def get_value(self, key):
		return self.values.get(key)

	def llen(self, key):
		return len(self.lists.get(key, []))

	def rpush(self, key, value):
		self.lists.setdefault(key, []).append(value.encode() if isinstance(value, str) else value)

	def lpop(self, key):
		items = self.lists.get(key) or []
		return items.pop(0) if items else None

	def expire_key(self, key, ttl):
		pass


def make_frappe(user=OWNER):
	cache = FakeCache()

	def throw(message, exc=Exception):
		raise exc(message)

	def get_value(doctype, name, fields=None, as_dict=False, **kw):
		if doctype == "Agent Run":
			if name == RUN:
				return SimpleNamespace(owner=OWNER, conversation=CONV)
			return SimpleNamespace(owner=OWNER, conversation=OTHER_CONV) if name == OTHER_RUN else None
		if doctype == "Agent Conversation":
			if name not in (CONV, OTHER_CONV):
				return None
			channel = "deskai" if name == CONV else "chat"
			return SimpleNamespace(owner=OWNER, channel=channel) if as_dict else OWNER
		return None

	return SimpleNamespace(
		session=SimpleNamespace(user=user),
		cache=lambda: cache,
		db=SimpleNamespace(get_value=get_value),
		throw=throw,
		publish_realtime=MagicMock(),
		PermissionError=PermissionDenied,
		ValidationError=Invalid,
		AuthenticationError=NotSignedIn,
		whitelist=frappe.whitelist,
	), cache


@pytest.fixture
def world(monkeypatch):
	def build(user=OWNER):
		fake, cache = make_frappe(user)
		for module in (steer, plan_gate):
			monkeypatch.setattr(module, "frappe", fake)
		monkeypatch.setattr(
			"huf.ai.deskai.modes.plan_gate.require_permission",
			lambda ok, message: None if ok else (_ for _ in ()).throw(PermissionDenied(message)),
		)
		return fake, cache

	return build


# --------------------------------------------------------------------------- steer queue
def test_enqueue_then_drain_in_order_and_sanitized(world):
	world()
	steer.enqueue(RUN, "use <b>sales</b>\x00 module")
	steer.enqueue(RUN, "then add a report")
	assert steer.drain(RUN) == ["use sales module", "then add a report"]
	assert steer.drain(RUN) == []


def test_guidance_status_reports_pending_for_the_owner_only(world):
	world()
	steer.enqueue(RUN, "one")
	assert steer.guidance_status(RUN) == {"pending": 1}
	steer.drain(RUN)
	assert steer.guidance_status(RUN) == {"pending": 0}
	world(user=OTHER)
	with pytest.raises(PermissionDenied):
		steer.guidance_status(RUN)


def test_only_the_run_owner_may_enqueue(world):
	world(user=OTHER)
	with pytest.raises(PermissionDenied):
		steer.enqueue(RUN, "hijack")
	with pytest.raises(PermissionDenied):
		steer.enqueue("NO-SUCH-RUN", "probe")
	assert steer.drain(RUN) == []


def test_cap_of_five_messages_and_2kb_each(world):
	world()
	steer.enqueue(RUN, "x" * 5000)
	assert len(steer.drain(RUN)[0]) == steer.MAX_CHARS
	for i in range(steer.MAX_MESSAGES):
		steer.enqueue(RUN, f"note {i}")
	with pytest.raises(Invalid):
		steer.enqueue(RUN, "one too many")
	assert len(steer.drain(RUN)) == steer.MAX_MESSAGES


def test_empty_guidance_is_refused(world):
	world()
	with pytest.raises(Invalid):
		steer.enqueue(RUN, "  <i></i> ")


def test_round_boundary_injects_user_message_and_publishes(world):
	fake, _ = world()
	steer.enqueue(RUN, "prefer the Student doctype")
	messages = [{"role": "tool", "content": "ok"}]
	count = steer.apply_at_round_boundary({"agent_run_id": RUN, "conversation_id": CONV}, messages)
	assert count == 1
	assert messages[-1]["role"] == "user"
	assert messages[-1]["content"].startswith("[User guidance]")
	assert "prefer the Student doctype" in messages[-1]["content"]
	event = fake.publish_realtime.call_args.kwargs
	assert event["event"] == f"conversation:{CONV}"
	assert event["message"]["type"] == "guidance_applied" and event["message"]["count"] == 1
	assert event["user"] == OWNER  # scoped to the conversation owner, never the whole site room


def test_guidance_is_deskai_only(world):
	fake, cache = world()
	with pytest.raises(PermissionDenied):
		steer.enqueue(OTHER_RUN, "steer a plain chat")  # a non-DeskAI run cannot be steered
	# even a note that got into the queue by another route is never injected into a non-DeskAI run
	cache.rpush(steer._key(OTHER_RUN), json.dumps({"text": "sneaky", "user": OWNER}))
	messages = [{"role": "user", "content": "hi"}]
	assert steer.apply_at_round_boundary({"agent_run_id": OTHER_RUN, "conversation_id": OTHER_CONV}, messages) == 0
	assert messages == [{"role": "user", "content": "hi"}]
	fake.publish_realtime.assert_not_called()


def test_round_boundary_is_a_noop_without_queued_guidance(world):
	fake, _ = world()
	messages = [{"role": "user", "content": "hi"}]
	assert steer.apply_at_round_boundary({"agent_run_id": RUN, "conversation_id": CONV}, messages) == 0
	assert steer.apply_at_round_boundary({}, messages) == 0
	assert steer.apply_at_round_boundary(None, messages) == 0
	assert messages == [{"role": "user", "content": "hi"}]
	fake.publish_realtime.assert_not_called()


def test_both_provider_round_loops_apply_guidance_before_the_model_call():
	"""Each tool loop (sync and streaming) calls the hook inside its round loop, before any budget/model work."""
	import ast

	tree = ast.parse((Path(steer.__file__).parents[2] / "ai" / "providers" / "litellm.py").read_text())
	loops = [
		n
		for n in ast.walk(tree)
		if isinstance(n, ast.For) and isinstance(n.target, ast.Name) and n.target.id == "round_num"
	]
	assert len(loops) == 2

	def hook_index(loop):
		for index, node in enumerate(loop.body):
			if any(
				isinstance(c, ast.Call) and getattr(c.func, "id", "") == "apply_at_round_boundary"
				for c in ast.walk(node)
			):
				return index
		return None

	for loop in loops:
		hook = hook_index(loop)
		assert hook is not None and hook <= 4, "guidance must be applied at the top of the round"
		before = ast.dump(ast.Module(body=loop.body[:hook], type_ignores=[]))
		assert "get_current_budget" not in before


# --------------------------------------------------------------------------- plan first
@pytest.mark.parametrize(
	"prompt",
	[
		"Plan first, then build the library app",
		"please plan it first",
		"Show me the plan before you start",
		"Before you do anything, plan how you will do this",
		"Propose a plan and wait for my OK",
		"First, show me the plan, then build it",
		"Don't build it yet, show me the plan",
		"Show me the plan before you build anything.",
		"Draft a plan and wait for my approval",
		"Do not change anything until I approve the plan",
	],
)
def test_detect_plan_first_positive(prompt):
	assert plan_gate.detect_plan_first(prompt)


@pytest.mark.parametrize(
	"prompt",
	[
		"Create a Student list page",
		"What is the floor plan field?",
		"Show me the student records",
		"Write a plan for the product launch",
		"Can you give me a plan for this?",
		"Give me a plan to learn Spanish",
		"Draft a plan of the new office",
		"Create a plan doctype",
		"",
		None,
		42,
	],
)
def test_detect_plan_first_negative(prompt):
	assert not plan_gate.detect_plan_first(prompt)


def call_tool(conversation=CONV):
	@session._tool(("x",))
	def deskai_propose_dummy(context, conversation_id, x=None):
		return {"status": "proposed"}

	return deskai_propose_dummy(conversation_id=conversation, x=1)


def test_gate_refuses_writes_then_allows_after_approval(world, monkeypatch):
	world()
	monkeypatch.setattr(session, "_active_context", lambda conversation_id: {})
	assert call_tool()["status"] == "proposed"  # gate off by default
	plan_gate.set_plan_first(CONV, True)
	refused = call_tool()
	assert refused["status"] == "error" and "deskai_propose_plan" in refused["error"]
	plan_gate.store_plan(CONV, "1. Create Student list")
	refused = call_tool()
	assert refused["status"] == "error" and "not been approved" in refused["error"]
	plan_gate.approve_plan(CONV)
	assert call_tool()["status"] == "proposed"


def test_edit_and_reject_keep_the_gate_closed(world, monkeypatch):
	world()
	monkeypatch.setattr(session, "_active_context", lambda conversation_id: {})
	plan_gate.set_plan_first(CONV, True)
	plan_gate.store_plan(CONV, "1. A")
	plan_gate.approve_plan(CONV)
	state = plan_gate.edit_plan(CONV, "1. A\n2. B")
	assert state["approved"] is False and state["plan"].endswith("2. B")
	assert call_tool()["status"] == "error"
	plan_gate.approve_plan(CONV)
	state = plan_gate.reject_plan(CONV)
	assert state["plan_first"] and not state["approved"] and state["plan"] == ""
	assert call_tool()["status"] == "error"
	with pytest.raises(Invalid):
		plan_gate.approve_plan(CONV)  # nothing to approve until a new plan exists


def test_propose_plan_itself_and_reads_are_never_gated(world):
	world()
	plan_gate.set_plan_first(CONV, True)
	assert plan_gate.refusal(CONV, plan_gate.PLAN_TOOL) is None
	assert plan_gate.refusal(CONV, "deskai_get_context") is None
	assert plan_gate.refusal(CONV, "deskai_propose_report")


def test_store_plan_publishes_and_only_owner_can_approve(world):
	fake, _ = world()
	plan_gate.set_plan_first(CONV, True)
	state = plan_gate.store_plan(CONV, "1. Do it")
	assert state["status"] == "proposed"
	assert fake.publish_realtime.call_args.kwargs["message"]["type"] == "plan_proposed"
	world(user=OTHER)
	with pytest.raises(PermissionDenied):
		plan_gate.approve_plan(CONV)
	with pytest.raises(PermissionDenied):
		plan_gate.set_plan_first(CONV, False)


def test_note_prompt_turns_the_gate_on_only_for_plan_requests(world):
	world()
	assert plan_gate.note_prompt(CONV, "Create a Student list")["plan_first"] is False
	assert plan_gate.note_prompt(CONV, "Plan first please")["status"] == "needed"
	plan_gate.store_plan(CONV, "1. x")
	assert plan_gate.note_prompt(CONV, "plan first again")["status"] == "proposed"  # does not wipe a pending plan
	assert plan_gate.set_plan_first(CONV, False)["status"] == "off"


def test_plan_tool_is_declared_and_exposed():
	from huf.ai.deskai.tools import declarations, propose_tools

	assert "deskai_propose_plan" in declarations.TOOL_NAMES
	assert callable(propose_tools.deskai_propose_plan)
	assert json.dumps(plan_gate.PLAN_TOOL)


def test_approval_is_one_shot_across_three_turns(world, monkeypatch):
	"""plan -> approve -> build -> the next normal turn writes freely and the toggle is off."""
	world()
	monkeypatch.setattr(session, "_active_context", lambda conversation_id: {})
	# turn 1: the user asks for a plan first; writes are refused, the plan is stored
	assert plan_gate.note_prompt(CONV, "Plan first, then build a page")["status"] == "needed"
	assert call_tool()["status"] == "error"
	plan_gate.store_plan(CONV, "1. Make the page")
	assert plan_gate.get_plan_state(CONV)["status"] == "proposed"
	# turn 2: approval opens the gate for the go-ahead run, and the switch goes off server-side
	view = plan_gate.approve_plan(CONV)
	assert view["status"] == "approved" and view["plan_first"] is False
	assert call_tool()["status"] == "proposed"
	# turn 3: a normal prompt neither re-arms the gate nor reports the toggle on
	view = plan_gate.note_prompt(CONV, "Now add a search box")
	assert view["plan_first"] is False
	assert call_tool()["status"] == "proposed"
	assert plan_gate.get_plan_state(CONV)["plan_first"] is False
	# a fresh request for a plan works again and does not resurrect the old plan
	view = plan_gate.note_prompt(CONV, "Plan first please")
	assert view["status"] == "needed" and view["plan"] == ""
	assert call_tool()["status"] == "error"


def test_same_plan_again_is_idempotent_per_revision(world):
	fake, _ = world()
	plan_gate.set_plan_first(CONV, True)
	first = plan_gate.store_plan(CONV, "1. Do it")
	again = plan_gate.store_plan(CONV, "1. Do it")
	assert again["revision"] == first["revision"]
	assert fake.publish_realtime.call_count == 1
	assert plan_gate.store_plan(CONV, "1. Do it\n2. More")["revision"] == first["revision"] + 1


def test_plan_tool_result_ends_the_deskai_run():
	from huf.ai.deskai.tools import speed

	result = {"status": "plan_proposed", "ends_run": True, "plan": "1. x"}
	items = [
		SimpleNamespace(
			type="tool_call_output_item",
			raw_item={"name": "deskai_propose_plan", "output": json.dumps(result), "id": "c1"},
		)
	]
	text = speed.tool_final(items, 1, ["c1"])
	assert text and "Nothing will be built until you approve" in text


def test_generic_write_tools_are_refused_while_the_gate_is_closed(world, monkeypatch):
	world()
	monkeypatch.setattr(
		"huf.ai.evals.sandbox.side_effect_for",
		lambda name, args=None, tool_type=None, ctx=None: "read" if name.startswith("get_") else "write",
	)
	assert plan_gate.generic_refusal(CONV, "create_document") is None  # no gate yet
	plan_gate.set_plan_first(CONV, True)
	assert "plan-first" in plan_gate.generic_refusal(CONV, "create_document")
	assert plan_gate.generic_refusal(CONV, "get_document") is None  # reads still work
	assert plan_gate.generic_refusal(CONV, "deskai_get_context") is None  # DeskAI tools have their own gate
	assert plan_gate.generic_refusal(OTHER_CONV, "create_document") is None  # other runs are untouched
	assert plan_gate.generic_refusal(None, "create_document") is None
	plan_gate.store_plan(CONV, "1. x")
	plan_gate.approve_plan(CONV)
	assert plan_gate.generic_refusal(CONV, "create_document") is None


def test_dispatchers_consult_the_generic_gate():
	root = Path(steer.__file__).parents[1]
	assert "generic_refusal" in (root / "tools" / "invocation.py").read_text()
	assert "generic_refusal" in (root / "mcp_support" / "call_gate.py").read_text()
