"""Voice relay proposals: fake relay, in-memory cache and approval store."""

# ruff: noqa: S101

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai import voice_actions as va
from huf.ai.deskai.contracts import ContractError, validate_voice_event

SITE = "huf.example.test"
OWNER = "owner@example.test"
OTHER = "other@example.test"
REV = "2026-12-01 12:00:00"
KIND = "voice_test_update"
SID = "sess-1"


class PermissionDenied(Exception):
	pass


class Auth(Exception):
	pass


class FakeFrappe:
	PermissionError = PermissionDenied
	AuthenticationError = Auth

	def __init__(self):
		self.store = {}
		self.rows = {}
		self.settings = {"enabled": 1, "voice_enabled": 1, "allowed_actions": [KIND], "gen": 1}
		self.session = SimpleNamespace(user=OWNER)
		self.local = SimpleNamespace(site=SITE)
		self.db = SimpleNamespace(sql=self.sql, commit=lambda: None)
		self.commits = 0

	def whitelist(self, **_):
		return lambda fn: fn

	def cache(self):
		s = self.store
		return SimpleNamespace(
			get_value=lambda k: json.loads(json.dumps(s[k])) if k in s else None,
			set_value=lambda k, v, expires_in_sec=None: s.__setitem__(k, json.loads(json.dumps(v))),
		)

	def set_user(self, user):
		self.session.user = user

	def log_error(self, **_):
		pass

	def get_doc(self, *args):
		if isinstance(args[0], dict):
			d = args[0]
			doc = SimpleNamespace(flags=SimpleNamespace())
			doc.insert = lambda **kw: self.rows.__setitem__(d["name"], SimpleNamespace(**d))
			return doc
		return SimpleNamespace(policy_generation=self.settings["gen"])

	def sql(self, query, params=None, as_dict=False):
		if query.startswith("select"):
			row = self.rows.get(params)
			return [row] if row else []
		row = self.rows.get(params)
		if row and row.status == "Pending":
			row.status = "Invalidated"
			return 1
		return 0


@pytest.fixture
def env(monkeypatch):
	f = FakeFrappe()
	for mod in (va, action_claims):
		monkeypatch.setattr(mod, "frappe", f)
	monkeypatch.setattr(
		va,
		"_settings_payload",
		lambda _s: {
			"enabled": bool(f.settings["enabled"]),
			"voice_enabled": bool(f.settings["voice_enabled"]),
			"allowed_actions": list(f.settings["allowed_actions"]),
		},
	)
	monkeypatch.setattr(va, "_end_engine_session", lambda *a: None)
	monkeypatch.setattr(action_registry, "_REGISTRY", dict(action_registry._REGISTRY))
	action_registry.register(KIND, None, KIND, True)
	return f


def context(**kw):
	c = {
		"version": 1,
		"context_id": "ctx-1",
		"site": SITE,
		"user": OWNER,
		"route": "/app/task/T1",
		"doctype": "Task",
		"docname": "T1",
		"modified": REV,
	}
	c.update(kw)
	return c


def opened(f, with_context=True):
	va.open_session(SID, user=OWNER, agent="Agent1")
	if with_context:
		va.set_context(SID, context())


def call_frame(call_id="c1", name=KIND, target=None, args=None):
	arguments = {
		"target": target or {"doctype": "Task", "docname": "T1"},
		"args": args or {"status": "Closed"},
	}
	return json.dumps(
		{
			"type": "response.function_call_arguments.done",
			"call_id": call_id,
			"name": name,
			"arguments": json.dumps(arguments),
		}
	)


def approval_of(out):
	return json.loads(out["to_browser"][0])


def claim(f, proposal, generation=None):
	f.set_user(OWNER)
	return action_claims.claim_approval(
		proposal["approval_id"], proposal["action"], policy_generation=generation or f.settings["gen"]
	)


def test_spoken_mutation_is_only_a_pending_proposal(env):
	opened(env)
	out = va.relay_frame(SID, call_frame())
	proposal = approval_of(out)
	assert proposal["type"] == va.PROPOSAL_FRAME and proposal["requires_on_screen_confirmation"]
	assert env.rows[proposal["approval_id"]].status == "Pending"
	assert proposal["action"]["expected_revision"] == REV
	result = json.loads(json.loads(out["to_provider"][0])["item"]["output"])
	assert result == {"status": "pending_on_screen_confirmation", "changed": False}
	# Only the dedicated confirmation claim consumes it.
	assert claim(env, proposal).kind == KIND
	assert env.rows[proposal["approval_id"]].status == "Invalidated"


def test_mid_proposal_disconnect_invalidates_approval(env):
	opened(env)
	proposal = approval_of(va.relay_frame(SID, call_frame()))
	va.end_call(SID)
	assert env.rows[proposal["approval_id"]].status == "Invalidated"
	with pytest.raises(ContractError, match="already been claimed"):
		claim(env, proposal)
	# Ended sessions emit disconnected and produce no further proposals.
	assert env.store[va.SESSION_KEY + SID]["state"] == "disconnected"
	assert va.relay_frame(SID, call_frame("c2")) == {"to_browser": [], "to_provider": []}


def test_stop_by_owner_invalidates_and_cross_user_rejected(env):
	opened(env)
	proposal = approval_of(va.relay_frame(SID, call_frame()))
	env.set_user(OTHER)
	for fn, args in (
		(va.stop_session, (SID,)),
		(va.reconnect_session, (SID,)),
		(va.report_state, (SID, "muted")),
		(va.set_context, (SID, context(user=OTHER))),
		(va.get_state, (SID,)),
	):
		with pytest.raises(PermissionDenied):
			fn(*args)
	assert env.rows[proposal["approval_id"]].status == "Pending"
	with pytest.raises(PermissionDenied):
		va.open_session(SID, user=OTHER)
	env.set_user(OWNER)
	va.stop_session(SID)
	assert env.rows[proposal["approval_id"]].status == "Invalidated"


def test_reconnect_by_owner_revokes_pending(env):
	opened(env)
	proposal = approval_of(va.relay_frame(SID, call_frame()))
	assert va.reconnect_session(SID)["sequence"] == 2
	assert env.rows[proposal["approval_id"]].status == "Invalidated"


def test_replay_and_stale_revision_denied(env):
	opened(env)
	first = approval_of(va.relay_frame(SID, call_frame()))
	again = approval_of(va.relay_frame(SID, call_frame()))
	assert again["approval_id"] == first["approval_id"] and again["replayed"] and len(env.rows) == 1
	claim(env, first)
	with pytest.raises(ContractError, match="already been claimed"):
		claim(env, first)
	# Record changed on screen: a new proposal binds the new revision; the old action no longer matches.
	va.set_context(SID, context(modified="2026-12-02 09:00:00"))
	second = approval_of(va.relay_frame(SID, call_frame("c2")))
	assert second["action"]["expected_revision"] == "2026-12-02 09:00:00"
	stale = dict(second["action"], expected_revision=REV)
	with pytest.raises(ContractError, match="does not match"):
		action_claims.claim_approval(second["approval_id"], stale, policy_generation=1)


def test_disable_during_confirm_race(env):
	opened(env)
	proposal = approval_of(va.relay_frame(SID, call_frame()))
	env.settings["gen"] = 2  # admin disabled DeskAI between propose and claim
	with pytest.raises(ContractError, match="does not match"):
		claim(env, proposal, generation=2)
	env.settings["enabled"] = 0
	rejected = va.relay_frame(SID, call_frame("c2"))
	assert "disabled" in json.loads(json.loads(rejected["to_provider"][0])["item"]["output"])["reason"]
	assert env.rows[proposal["approval_id"]].status == "Invalidated"


@pytest.mark.parametrize(
	"frame,reason",
	[
		(call_frame(name="unknown_kind"), "unknown action kind"),
		(call_frame(target={"doctype": "Task", "docname": "T2"}), "does not match the record on screen"),
		(call_frame(args=None).replace('"arguments": ', '"x": '), "missing or too large"),
	],
)
def test_bad_frames_are_rejected_without_proposal(env, frame, reason):
	opened(env)
	out = va.relay_frame(SID, frame)
	assert reason in json.loads(json.loads(out["to_provider"][0])["item"]["output"])["reason"]
	assert not env.rows and not out["to_browser"]


def test_requires_context_policy_and_authenticated_owner(env):
	opened(env, with_context=False)
	out = va.relay_frame(SID, call_frame())
	assert "no reviewed record context" in out["to_provider"][0]
	va.set_context(SID, context())
	env.settings["allowed_actions"] = []
	assert "not enabled" in va.relay_frame(SID, call_frame("c2"))["to_provider"][0]
	env.settings["allowed_actions"] = [KIND]
	env.settings["voice_enabled"] = 0
	assert "voice is disabled" in va.relay_frame(SID, call_frame("c3"))["to_provider"][0]
	anon = "sess-anon"
	va.open_session(anon, user=None)
	assert "authenticated session" in va.relay_frame(anon, call_frame())["to_provider"][0]
	assert not env.rows


def test_state_events_are_sequenced_and_valid(env):
	opened(env)
	events = []
	for t in (
		"session.created",
		"response.audio.delta",
		"response.audio.delta",
		"input_audio_buffer.speech_started",
		"response.done",
	):
		for text in va.relay_frame(SID, json.dumps({"type": t}))["to_browser"]:
			events.append(json.loads(text))
	states = [e["state"] for e in events]
	assert states == ["listening", "speaking", "interrupted", "listening"]
	seqs = [e["sequence"] for e in events]
	assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
	for e in events:
		validate_voice_event({k: e[k] for k in ("version", "session_id", "sequence", "state")})
	assert va.report_state(SID, "muted")["state"] == "muted"
	with pytest.raises(ContractError):
		va.report_state(SID, "speaking")


def test_relay_never_raises_on_garbage(env):
	opened(env)
	for raw in ("not json", "[]", json.dumps({"type": va.FUNCTION_CALL_DONE})):
		va.relay_frame(SID, raw)
	assert va.relay_frame("missing", call_frame()) == {"to_browser": [], "to_provider": []}
