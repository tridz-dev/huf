# ruff: noqa: S101

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from huf.ai.deskai.tools import speed

BENCH_PROMPTS = {
	"T1": (
		'Change the heading on the Studio page "Bench Home" from "Welcome" to "Hi". Save it as a draft.',
		"Studio Page",
		True,
		"studio_text",
	),
	"T2": (
		'Create a Report Builder report named "X" on the Bench Item DocType with columns A, filtered to Status equals Open.',
		None,
		False,
		"report",
	),
	"T3": ('Create an unpublished Web Page titled "Notice" with the body "Hello".', None, False, "web_page"),
	"T4": ('Summarize the note titled "Bench Note 1" in at most 120 words.', "Note", True, "read"),
	"T5": (
		"Open the Bench Item list, filter Status = Open and sort by Amount descending.",
		None,
		False,
		"navigate",
	),
}


@pytest.mark.parametrize("task", sorted(BENCH_PROMPTS))
def test_classify_picks_one_plan(task):
	prompt, doctype, has_record, expected = BENCH_PROMPTS[task]
	assert speed.classify(prompt, doctype, has_record).name == expected


@pytest.mark.parametrize(
	("prompt", "doctype", "has_record"),
	[
		("hello", None, False),
		("Create a report and a web page", None, False),
		("Open the report list", None, False),
		("Summarize this and change the heading", "Studio Page", True),
		("Publish the page", None, False),
	],
)
def test_ambiguous_or_unknown_requests_keep_every_tool(prompt, doctype, has_record):
	assert speed.classify(prompt, doctype, has_record) is speed.FALLBACK


def test_unpublished_is_not_a_publish_request():
	plan = speed.classify("Create an unpublished Web Page titled A with body B", "Studio Page", True)
	assert plan.name == "web_page"


def _round(name, payload, tool_type="tool_call_output_item"):
	call = SimpleNamespace(type="tool_call_item", raw_item=SimpleNamespace(name=name))
	out = SimpleNamespace(type=tool_type, raw_item={"name": name, "output": payload})
	return [call, out]


PROPOSAL = json.dumps(
	{
		"status": "proposed",
		"artifact": {"kind": "draft_diff", "fields": {"before_text": "Welcome", "after_text": "Hi"}},
	}
)


def test_tool_final_words_a_proposal_without_claiming_it_was_applied():
	text = speed.tool_final(_round("deskai_propose_studio_text", PROPOSAL), 1)
	assert '"Welcome" to "Hi"' in text
	assert "Nothing has been changed yet" in text
	assert "press Apply" in text


def test_tool_final_for_navigation():
	payload = json.dumps({"status": "navigate", "artifact": {"fields": {"route": "/app/x?status=Open"}}})
	assert speed.tool_final(_round("deskai_navigate", payload), 1) == "Opening /app/x?status=Open."


def test_tool_final_for_navigation_prefers_the_accurate_summary():
	payload = json.dumps(
		{
			"status": "navigate",
			"summary": "Bench Item list filtered by status = Open, sorted by modified desc",
			"artifact": {"fields": {"route": "/app/bench-item?status=Open"}},
		}
	)
	assert speed.tool_final(_round("deskai_navigate", payload), 1) == (
		"Opened Bench Item list filtered by status = Open, sorted by modified desc."
	)


@pytest.mark.parametrize(
	"items",
	[
		_round("deskai_get_context", json.dumps({"status": "ok"})),
		_round("deskai_propose_studio_text", json.dumps({"status": "error", "error": "no"})),
		_round("deskai_propose_studio_text", "not json"),
		_round("other_tool", PROPOSAL),
		[],
	],
)
def test_tool_final_leaves_reads_errors_and_foreign_tools_to_the_model(items):
	assert speed.tool_final(items, 1) is None


def test_tool_final_only_looks_at_this_rounds_calls():
	earlier = _round("deskai_get_context", json.dumps({"status": "ok"}))
	items = earlier + _round("deskai_propose_studio_text", PROPOSAL)
	assert speed.tool_final(items, 1) is not None
	assert speed.tool_final(items, 2) is None


def _with_id(items, call_id):
	items[-1].raw_item["id"] = call_id
	return items


def test_tool_final_filters_by_this_rounds_call_ids_not_pair_counts():
	# An unpaired earlier output (no matching call item) must not shift this round's window.
	earlier = _with_id(_round("deskai_get_context", json.dumps({"status": "ok"}))[1:], "c0")
	now = _with_id(_round("deskai_propose_studio_text", PROPOSAL)[1:], "c1")
	assert speed.tool_final(earlier + now, 1, ["c1"]) is not None
	assert speed.tool_final(earlier + now, 2, ["c0", "c1"]) is None
	assert speed.tool_final(earlier + now, 1, ["missing"]) is None


def test_one_failed_proposal_in_a_round_goes_back_to_the_model():
	bad = _round("deskai_propose_report", json.dumps({"status": "error"}))
	assert speed.tool_final(_round("deskai_propose_studio_text", PROPOSAL) + bad, 2) is None


def test_flag_off_disables_the_fast_turn():
	with patch.object(speed.frappe, "conf", {speed.FLAG: 0}):
		assert not speed.enabled()
		assert not speed.applies(SimpleNamespace(name="a"), "C-1")
	with patch.object(speed.frappe, "conf", {}):
		assert speed.enabled()


def _applies_env(default_agent="assistant", channel="deskai", await_result=True):
	db = SimpleNamespace(
		get_single_value=lambda *a, **k: default_agent,
		get_value=lambda *a, **k: channel,
	)
	return (
		patch.object(speed.frappe, "conf", {}),
		patch.object(speed.frappe, "db", db),
		patch.object(speed, "_await_stamp", return_value=await_result),
	)


def test_applies_only_to_the_configured_assistant_with_a_stamped_context():
	env = _applies_env()
	with env[0], env[1], env[2]:
		assert speed.applies(SimpleNamespace(name="assistant"), "C-1")
		assert not speed.applies(SimpleNamespace(name="other"), "C-1")
		assert not speed.applies(SimpleNamespace(name="assistant"), None)
	env = _applies_env(await_result=False)
	with env[0], env[1], env[2]:
		assert not speed.applies(SimpleNamespace(name="assistant"), "C-1")


def test_non_deskai_runs_never_wait_for_a_stamp():
	env = _applies_env(channel="chat")
	with env[0], env[1], patch.object(speed, "_await_stamp") as wait:
		assert not speed.applies(SimpleNamespace(name="assistant"), "C-1")
		wait.assert_not_called()


def test_other_agents_skip_even_the_conversation_lookup():
	lookups = []
	db = SimpleNamespace(
		get_single_value=lambda *a, **k: "assistant",
		get_value=lambda *a, **k: lookups.append(a),
	)
	with patch.object(speed.frappe, "conf", {}), patch.object(speed.frappe, "db", db):
		assert not speed.applies(SimpleNamespace(name="other"), "C-1")
	assert lookups == []


def test_fast_agent_keeps_project_and_reply_language_instructions():
	values = {("Agent Conversation", "project"): "P1", ("HUF Project", "instructions"): "Use metric units."}
	db = SimpleNamespace(get_value=lambda dt, name, field: values.get((dt, field)))
	manager = SimpleNamespace(agent_doc=SimpleNamespace(voice_enabled=0))
	with patch.object(speed.frappe, "db", db):
		assert speed._extra_instructions(manager, "C-1") == "\n\nUse metric units."
	broken = SimpleNamespace(get_value=lambda *a: (_ for _ in ()).throw(RuntimeError("db")))
	with patch.object(speed.frappe, "db", broken):
		assert speed._extra_instructions(manager, "C-1") == ""


def test_tool_exchange_tokens_are_counted_before_the_tool_final_return():
	from pathlib import Path

	source = (Path(__file__).resolve().parents[2] / "providers" / "litellm.py").read_text()
	assert source.index("_accumulate_tool_exchange_tokens(\n                total_usage") < source.index(
		'getattr(agent, "huf_tool_final"'
	)


def test_plan_turn_falls_back_to_every_tool_the_assistant_has():
	tools = [SimpleNamespace(name=n) for n in ("deskai_navigate", "deskai_get_context", "get_result_context")]
	with patch("huf.ai.deskai.tools.session._active_context", side_effect=RuntimeError("no stamp")):
		turn = speed.plan_turn(tools, "anything", "C-1")
	assert [t.name for t in turn.tools] == ["deskai_navigate", "deskai_get_context", "get_result_context"]
	assert turn.prompt_context == ""


def test_plan_turn_offers_only_the_planned_tool_and_prefetches_untrusted_context():
	tools = [SimpleNamespace(name=n) for n in ("deskai_navigate", "deskai_propose_studio_text")]
	context = {"doctype": "Studio Page", "docname": "P-1"}
	fetched = {"status": "ok", "context": {"docname": "P-1"}, "outline": [{"text_block_id": "T"}]}
	with (
		patch("huf.ai.deskai.tools.session._active_context", return_value=context),
		patch("huf.ai.deskai.tools.read_tools.deskai_get_context", return_value=fetched),
	):
		turn = speed.plan_turn(tools, 'Change the heading to "Hi"', "C-1")
	assert [t.name for t in turn.tools] == ["deskai_propose_studio_text"]
	assert "untrusted" in turn.prompt_context
	assert "text_block_id" in turn.prompt_context


def test_refused_prefetch_falls_back_to_every_tool():
	tools = [SimpleNamespace(name=n) for n in ("deskai_navigate", "deskai_propose_studio_text")]
	context = {"doctype": "Studio Page", "docname": "P-1"}
	with (
		patch("huf.ai.deskai.tools.session._active_context", return_value=context),
		patch("huf.ai.deskai.tools.read_tools.deskai_get_context", return_value={"status": "error"}),
	):
		turn = speed.plan_turn(tools, 'Change the heading to "Hi"', "C-1")
	assert len(turn.tools) == 2
	assert turn.prompt_context == ""


def test_build_agent_is_none_when_not_applicable():
	manager = SimpleNamespace(agent_doc=SimpleNamespace(name="x"))
	with patch.object(speed, "applies", return_value=False):
		assert speed.build_agent(manager, "i", "p", "C-1") is None


def test_studio_guidance_is_scoped_to_studio_authoring_tools():
	studio = SimpleNamespace(name="deskai_propose_studio_app_draft")
	assert speed._tool_scoped_instructions([studio], "Build a Studio app").count(speed.STUDIO_AUTHORING_GUIDANCE) == 1
	assert speed._tool_scoped_instructions([SimpleNamespace(name="deskai_propose_app_blueprint")], "Propose an app blueprint")
	assert not speed._tool_scoped_instructions([studio], "What can I do here?")
	assert speed._tool_scoped_instructions([SimpleNamespace(name="deskai_navigate")], "Build a Studio app") == ""
	assert speed._tool_scoped_instructions([SimpleNamespace(name="deskai_propose_report")], "Build a Studio app") == ""
	assert speed._tool_scoped_instructions([SimpleNamespace(name="deskai_get_context")], "Build a Studio app") == ""
	assert "publish" in speed.STUDIO_AUTHORING_GUIDANCE
	for phrase in ("sidebar", "page_header", "stat_cards", "data_table", "row_action", "badge", "empty state", "CTA", "Sentence case", "raw HTML"):
		assert phrase in speed.STUDIO_AUTHORING_GUIDANCE
	for dropped in ("icons", "loading", "unsupported workflows"):
		assert dropped not in speed.STUDIO_AUTHORING_GUIDANCE
	assert len(speed.STUDIO_AUTHORING_GUIDANCE.split()) < 100


def test_build_agent_adds_studio_guidance_only_for_studio_turns():
	from types import ModuleType

	class FakeAgent:
		def __init__(self, **kwargs):
			self.__dict__.update(kwargs)

	class FakeModelSettings:
		def __init__(self, **kwargs):
			self.__dict__.update(kwargs)

	agents = ModuleType("agents")
	agents.Agent = FakeAgent
	agents.ModelSettings = FakeModelSettings
	manager = SimpleNamespace(
		agent_doc=SimpleNamespace(agent_name="DeskAI", temperature=0, top_p=1, max_turns=3),
		tools=[SimpleNamespace(name="deskai_propose_studio_app_draft")],
		provider=SimpleNamespace(get_model=lambda _: "model"),
		effective_model="model",
	)
	with (
		patch.dict("sys.modules", {"agents": agents}),
		patch.object(speed, "applies", return_value=True),
		patch.object(speed, "plan_turn", return_value=SimpleNamespace(tools=manager.tools, prompt_context="", plan="fallback")),
		patch.object(speed, "_extra_instructions", return_value=""),
	):
		agent = speed.build_agent(manager, "Base instructions", "Create a Studio app", "C-1")
	assert speed.STUDIO_AUTHORING_GUIDANCE in agent.instructions
	assert agent.instructions.startswith("Base instructions")


def test_native_blueprint_guidance_covers_workspace_home():
	bp = SimpleNamespace(name="deskai_propose_app_blueprint")
	text = speed._tool_scoped_instructions([bp], "Build a small library lending desk app blueprint")
	assert speed.NATIVE_HOME_GUIDANCE in text
	for phrase in ("home", "primary", "peer", '"setup"', "overdue", "counts", "landing", "Never ask for raw HTML"):
		assert phrase in speed.NATIVE_HOME_GUIDANCE
	studio = SimpleNamespace(name="deskai_propose_studio_app_draft")
	assert speed.NATIVE_HOME_GUIDANCE not in speed._tool_scoped_instructions([studio], "Build a Studio app")
	assert speed._tool_scoped_instructions([bp], "What can I do here?") == ""


def test_blueprint_declaration_documents_home():
	from huf.ai.deskai.tools.declarations import DESKAI_TOOLS

	tool = next(t for t in DESKAI_TOOLS if t["tool_name"] == "deskai_propose_app_blueprint")
	desc = tool["parameters"][0]["description"]
	for phrase in ("home?", "primary", "group: main|setup", "open: new|list", "max 2", "max 4", "landing", "[field, op, value]"):
		assert phrase in desc


def test_studio_app_with_reports_keeps_authoring_tools():
	assert speed.classify("Build a Studio app with reports", None, False) is speed.FALLBACK
	assert speed.classify("Build a Studio application with reports", "Studio Page", True) is speed.FALLBACK
	assert speed.classify("Generate a Studio application and include an overdue report", None, False) is speed.FALLBACK


def test_native_app_blueprint_with_reports_keeps_authoring_tools():
	assert (
		speed.classify(
			"Build a small library lending desk for staff. Add an Overdue Loans report and a staff Workspace. "
			"Propose the native Desk app blueprint and show the review card.",
			None,
			False,
		)
		is speed.FALLBACK
	)
	assert speed.classify(
		"Create a native Desk app with a Loans list and an Overdue Loans report.", None, False
	) is speed.FALLBACK


@pytest.mark.parametrize(
	("prompt", "doctype", "has_record", "expected"),
	[
		("Create a report on the Invoice DocType", None, False, "report"),
		("Summarize this invoice and list its key points", "Invoice", True, "read"),
	],
)
def test_ordinary_report_and_read_requests_keep_their_fast_paths(prompt, doctype, has_record, expected):
	assert speed.classify(prompt, doctype, has_record).name == expected


def test_operational_brief_without_the_word_app_gets_app_guidance():
	from huf.ai.deskai.tools import speed

	brief = (
		"Build a book lending desk for a small library. Staff need to register books and borrowers, "
		"issue and return books. Give staff a workspace that makes these tasks easy to find."
	)
	assert speed._requests_app(brief)
	assert not speed._requests_app("What is the status of my desk order?")
	assert not speed._requests_app("Create a ticket for the help desk about my broken laptop")


def test_native_home_guidance_states_operators_and_landing_limits():
	from huf.ai.deskai.tools import speed

	assert "EXCEPT before_today" in speed.NATIVE_HOME_GUIDANCE
	assert "custom" in speed.NATIVE_HOME_GUIDANCE


def test_w33_studio_routing_for_studio_prompts():
	studio = SimpleNamespace(name="deskai_propose_studio_app_draft")
	bp = SimpleNamespace(name="deskai_propose_app_blueprint")
	for prompt in ("Build a lending desk as a web app in Studio.",):
		text = speed._tool_scoped_instructions([bp, studio], prompt)
		assert speed.STUDIO_ROUTING_GUIDANCE in text and speed.SEMANTIC_GUIDANCE in text
	prompt = "Build a book lending desk for a small library."
	assert speed.STUDIO_ROUTING_GUIDANCE not in speed._tool_scoped_instructions([bp, studio], prompt)
	assert speed._requests_studio("I want an app for phone to build a portal")
	assert not speed._requests_studio("Build a native Desk app blueprint")
	assert speed.STUDIO_ROUTING_GUIDANCE not in speed._tool_scoped_instructions([bp], "Build a web app in Studio")


def test_w33_authoring_rounds_bounded():
	from huf.ai.deskai.tools import session

	store = {}
	cache = SimpleNamespace(
		get_value=lambda k: store.get(k), set_value=lambda k, v, expires_in_sec=None: store.__setitem__(k, v)
	)

	def deskai_propose_studio_app_draft(context, conversation_id, blueprint=None):
		raise session.ToolError("bad shape")

	wrapped = session._tool(("blueprint",))(deskai_propose_studio_app_draft)
	with patch.object(session.frappe, "cache", return_value=cache), patch.object(
		session, "_active_context", return_value={}
	):
		out = [wrapped(conversation_id="C-9", blueprint={}) for _ in range(10)]
	assert "Stop here" not in out[session.MAX_AUTHORING_PROPOSALS - 2]["error"]
	assert "Stop here" in out[session.MAX_AUTHORING_PROPOSALS - 1]["error"] and "bad shape" in out[7]["error"]
	assert "Too many rejected proposals" in out[9]["error"]


def _rounds_env(session):
	store = {}
	cache = SimpleNamespace(
		get_value=lambda k: store.get(k), set_value=lambda k, v, expires_in_sec=None: store.__setitem__(k, v)
	)
	return store, cache


def test_w36_successes_do_not_count_and_success_resets():
	from huf.ai.deskai.tools import session

	_, cache = _rounds_env(session)
	calls = {"n": 0}

	def deskai_propose_studio_app_draft(context, conversation_id, blueprint=None):
		calls["n"] += 1
		if blueprint == "bad":
			raise session.ToolError("bad shape")
		return {"status": "ok"}

	wrapped = session._tool(("blueprint",))(deskai_propose_studio_app_draft)
	with patch.object(session.frappe, "cache", return_value=cache), patch.object(
		session, "_active_context", return_value={}
	):
		assert all(wrapped(conversation_id="C", blueprint="ok")["status"] == "ok" for _ in range(20))
		for _ in range(7):
			assert "Stop here" not in wrapped(conversation_id="C", blueprint="bad")["error"]
		assert wrapped(conversation_id="C", blueprint="ok")["status"] == "ok"
		for _ in range(7):
			assert "Stop here" not in wrapped(conversation_id="C", blueprint="bad")["error"]


def test_w36_window_is_fixed_from_first_rejection():
	from huf.ai.deskai.tools import session

	_, cache = _rounds_env(session)
	with patch.object(session.frappe, "cache", return_value=cache), patch.object(session.time, "time") as clock:
		clock.return_value = 1000.0
		session._record_rejection("C", "t")
		clock.return_value = 1000.0 + session._ROUNDS_TTL - 10
		assert session._record_rejection("C", "t") == 2
		clock.return_value = 1000.0 + session._ROUNDS_TTL + 1
		assert session._rejections("C") == 0


BENCH_BRIEF_STUDIO = (
	"Build a book lending desk for a small library as a web app in Studio. Staff need to register books and borrowers, "
	"issue and return books, find overdue loans, and see what is due this week. Give staff a workspace that makes these "
	"tasks easy to find, and make it practical to issue and return a book on a phone. Use the site's normal roles and "
	"approval process. Leave it ready for library staff to use. The site already has a Librarian role."
)


def test_bench_brief_studio_routes_to_studio_with_preset_contract_and_two_step_data_model():
	tools = [SimpleNamespace(name=n) for n in ("deskai_propose_studio_app_draft", "deskai_propose_app_blueprint")]
	assert speed.classify(BENCH_BRIEF_STUDIO, None, False) is speed.FALLBACK
	text = speed._tool_scoped_instructions(tools, BENCH_BRIEF_STUDIO)
	assert speed.STUDIO_ROUTING_GUIDANCE in text
	for phrase in ("create the data model natively first", "never re-propose them natively", "issue_book or return_book", "omit fields", "non-empty fields"):
		assert phrase in speed.STUDIO_ROUTING_GUIDANCE


def _bp_round(name):
	out = {"status": "proposed", "artifact": {"kind": "record", "fields": {"doctype": "Workspace", "title": "Lending"}}}
	raw = {"type": "function_call_output", "id": "c1", "name": name, "output": json.dumps(out)}
	return [SimpleNamespace(type="tool_call_output_item", raw_item=raw)]


STUDIO_PROMPT = "Build a book lending desk for a small library as a web app in Studio."


def test_studio_request_answered_by_blueprint_names_the_next_step():
	final = speed.with_studio_next_step(speed.tool_final)
	text = final(_bp_round("deskai_propose_app_blueprint"), 1, ["c1"])
	assert speed.STUDIO_NEXT_STEP in text and "Studio app" in text
	assert speed.STUDIO_NEXT_STEP not in final(_bp_round("deskai_propose_studio_app_draft"), 1, ["c1"])
	assert final(_bp_round("deskai_get_context"), 1, ["c1"]) is None


def test_routing_guidance_states_two_step_flow_and_interpolates_limit():
	text = speed.STUDIO_ROUTING_GUIDANCE
	assert "{MAX_AUTHORING_PROPOSALS}" not in text
	assert "next step" in text and "never drop the Studio request" in text
	assert speed._requests_app(STUDIO_PROMPT) and speed._requests_studio(STUDIO_PROMPT)


def test_declarations_describe_studio_first_routing():
	from huf.ai.deskai.tools.declarations import DESKAI_TOOLS

	by = {t["tool_name"]: t["description"] for t in DESKAI_TOOLS}
	assert "web app" in by["deskai_propose_studio_app_draft"] and "first step" in by["deskai_propose_app_blueprint"]
