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
		monkeypatch.setattr(
			steer,
			"require_permission",
			lambda ok, message="Not permitted": None if (ok() if callable(ok) else ok) else (_ for _ in ()).throw(PermissionDenied(message)),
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


# --------------------------------------------------------------------------- persisted guidance
class FakeStore:
	"""Agent Message rows of one run as the persist helper sees them."""

	def __init__(self):
		self.rows, self.events = [], []

	def get_all(self, doctype, filters=None, **kw):
		prefix = filters["client_message_id"][1].rstrip("%")
		return [r["client_message_id"] for r in self.rows if r["client_message_id"].startswith(prefix)]

	def exists(self, doctype, filters=None, **kw):
		return any(r["client_message_id"] == filters["client_message_id"] for r in self.rows)

	def add_message(self, manager, conversation, role, content, provider, model, agent, **kw):
		self.rows.append(
			{"role": role, "content": content, "conversation": conversation.name, **kw}
		)
		self.events.append(("guidance", kw["client_message_id"]))


@pytest.fixture
def store(world, monkeypatch):
	fake, cache = world()
	db = FakeStore()
	fake.get_all = db.get_all
	fake.db.exists = db.exists
	fake.log_error = MagicMock()
	fake.get_traceback = lambda: ""
	from huf.ai import conversation_manager as cm_module
	from huf.ai import transaction

	monkeypatch.setattr(cm_module.ConversationManager, "__init__", lambda self, *a, **k: None)
	monkeypatch.setattr(cm_module.ConversationManager, "add_message", lambda self, *a, **k: db.add_message(self, *a, **k))
	monkeypatch.setattr(transaction, "transaction_checkpoint", lambda **k: None)
	return fake, db


CTX = {"agent_run_id": RUN, "conversation_id": CONV, "agent_name": "DeskAI"}


def test_live_mode_writes_one_user_row_with_the_exact_injected_text(store):
	_, db = store
	steer.enqueue(RUN, "prefer the Student doctype")
	messages = [{"role": "tool", "content": "ok"}]
	assert steer.apply_at_round_boundary(dict(CTX), messages, live=True) == 1
	assert len(db.rows) == 1
	row = db.rows[0]
	assert row["role"] == "user" and row["content"] == messages[-1]["content"]
	assert row["client_message_id"].startswith(f"guidance:{RUN}:1:") and row["run_name"] == RUN
	assert row["raw_payload"] == {"guidance": ["prefer the Student doctype"]}
	assert row["conversation"] == CONV


def test_nothing_is_written_when_no_guidance_is_queued_or_run_is_not_deskai(store):
	_, db = store
	steer.apply_at_round_boundary(dict(CTX), [], live=True)
	steer.apply_at_round_boundary({"agent_run_id": OTHER_RUN, "conversation_id": OTHER_CONV}, [], live=True)
	assert db.rows == []


def test_deferred_batches_wait_for_their_item_offset_and_keep_order(store):
	_, db = store
	ctx = dict(CTX)
	steer.enqueue(RUN, "first")
	steer.apply_at_round_boundary(ctx, [], position=2)  # after one call+result pair
	steer.enqueue(RUN, "second")
	steer.apply_at_round_boundary(ctx, [], position=4)
	assert db.rows == []  # the run's own rows are not written yet, so neither is guidance
	items = ["call1", "out1", "call2", "out2", "call3", "out3"]
	trace = []
	for offset, item in enumerate(items):
		before = len(db.events)
		steer.write_deferred(ctx, offset)
		trace += [e[0] for e in db.events[before:]]
		trace.append(item)
	steer.write_deferred(ctx)
	assert trace == ["call1", "out1", "guidance", "call2", "out2", "guidance", "call3", "out3"]
	assert [r["raw_payload"]["guidance"] for r in db.rows] == [["first"], ["second"]]
	ids = [r["client_message_id"] for r in db.rows]
	assert len(set(ids)) == 2 and ids[0].startswith(f"guidance:{RUN}:1:") and ids[1].startswith(f"guidance:{RUN}:2:")


def test_guidance_after_the_last_round_is_flushed_once_before_the_final_answer(store):
	_, db = store
	ctx = dict(CTX)
	steer.enqueue(RUN, "wrap up")
	steer.apply_at_round_boundary(ctx, [], position=2)
	for offset in range(2):
		steer.write_deferred(ctx, offset)
	assert db.rows == []
	assert steer.write_deferred(ctx) == 1
	assert steer.write_deferred(ctx) == 0  # a second flush (retry) adds nothing
	assert len(db.rows) == 1


def test_persisting_the_same_batch_twice_is_a_noop(store):
	_, db = store
	ctx = dict(CTX)
	assert steer.persist_guidance(ctx, ["again"], 1) is True
	assert steer.persist_guidance(ctx, ["again"], 1) is False  # a retry of the same batch
	assert len(db.rows) == 1
	# without an ordinal the notes hash alone keys the batch
	assert steer.persist_guidance(ctx, ["other"]) is True
	assert steer.persist_guidance(ctx, ["other"]) is False
	assert len(db.rows) == 2


def test_the_same_note_sent_in_two_rounds_is_two_rows(store):
	_, db = store
	ctx = dict(CTX)
	for _ in range(2):
		steer.enqueue(RUN, "same note")
		steer.apply_at_round_boundary(ctx, [], live=True)
	assert len(db.rows) == 2 and ctx["_guidance_seq"] == 2


def test_guidance_is_written_when_the_provider_call_fails_or_is_cancelled():
	source = (Path(steer.__file__).parents[2] / "ai" / "agent" / "integration.py").read_text()
	call = source.index("result = _run_async_safely(_run_with_mcp_pool())")
	handler = source.index("except BaseException:", call)
	assert handler - call < 200
	assert "_write_guidance_on_stop(context)" in source[handler : handler + 500]


def test_a_failing_write_never_breaks_the_run(store, monkeypatch):
	fake, db = store
	fake.db.exists = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down"))
	steer.enqueue(RUN, "x")
	messages = []
	assert steer.apply_at_round_boundary(dict(CTX), messages, live=True) == 1
	assert messages and fake.log_error.called


def test_the_deferred_writer_is_wired_in_the_sync_runner_in_order():
	source = (Path(steer.__file__).parents[2] / "ai" / "agent" / "integration.py").read_text()
	loop = source.index("for _item_offset, item in enumerate(new_items):")
	assert source.index("_write_guidance(context, _item_offset)") > loop
	final = source.index('agent_message = conv_manager.add_message(conversation, "agent", final_output')
	assert source.index("_write_guidance(context)  #") < final


def test_stored_guidance_rebuilds_into_the_next_turn_after_the_tool_results_it_followed():
	import json as _json

	from huf.ai.conversation_manager import ConversationManager

	def row(role, content, index, **kw):
		base = {
			"name": f"M{index}", "role": role, "kind": "Message", "content": content, "context_policy": None,
			"context_summary": None, "reference_doctype": None, "reference_name": None, "record_kind": None,
			"tool_call": None, "tool_call_id": None, "tool_calls": None, "agent_run": RUN, "creation": index,
		}
		base.update(kw)
		return base

	def tool(cid):
		call = [{"id": cid, "type": "function", "function": {"name": "t", "arguments": "{}"}}]
		return row(
			"agent", f"Requesting Tool: t\nArguments: {{}}\n\n**Tool Result:**\nres-{cid}", int(cid[1:]),
			kind="Tool Result", tool_call="L" + cid, tool_call_id=cid, record_kind="tool_result", tool_calls=_json.dumps(call),
		)

	guidance = steer.guidance_message(["use blue"])["content"]
	rows = [
		row("user", "build it", 1), tool("c2"), row("user", guidance, 3, client_message_id=f"guidance:{RUN}:0"), tool("c4"),
		row("agent", "done", 5),
	]
	manager = ConversationManager("a", channel="deskai", external_id="1")
	import frappe as _frappe

	original = _frappe.get_all
	_frappe.get_all = lambda *a, **k: list(reversed(rows))
	try:
		out = manager.get_conversation_history("C", limit=50)
	finally:
		_frappe.get_all = original
	assert [m["role"] for m in out] == ["user", "assistant", "tool", "user", "assistant", "tool", "assistant"]
	assert out[3]["content"] == guidance
	# never between an assistant tool_calls message and its tool result
	for i, m in enumerate(out):
		if m["role"] == "assistant" and m.get("tool_calls"):
			assert out[i + 1]["role"] == "tool" and out[i + 1]["tool_call_id"] == m["tool_calls"][0]["id"]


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
