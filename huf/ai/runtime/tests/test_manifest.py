"""Tests for the execution manifest v1 core and builder (T01-PR6). Bench-free."""

import ast
import copy
import json
import pathlib
import unittest
from types import SimpleNamespace

from huf.ai.runtime.core import manifest as m
from huf.ai.runtime.manifest_builder import build_manifest_from_docs, effect_class_for

HERE = pathlib.Path(__file__).parent
CORE = HERE.parent / "core"
KEY = m.derive_key("site-encryption-key", 1)
NOW = 1_800_000_000


def fixture(name):
	return json.loads((HERE / "fixtures" / name).read_text())


def leaf_paths(obj, path=()):
	if isinstance(obj, dict):
		for k, v in obj.items():
			yield from leaf_paths(v, (*path, k))
	elif isinstance(obj, list):
		for i, v in enumerate(obj):
			yield from leaf_paths(v, (*path, i))
	else:
		yield path


def mutate(obj, path):
	cur = obj
	for p in path[:-1]:
		cur = cur[p]
	v = cur[path[-1]]
	if isinstance(v, bool):
		cur[path[-1]] = not v
	elif isinstance(v, int):
		cur[path[-1]] = v + 1
	elif v is None:
		cur[path[-1]] = "x"
	else:
		cur[path[-1]] = f"{v}x"


def agent_doc(**kw):
	base = dict(
		name="Helper",
		provider="OpenAI",
		model="gpt-4o-mini",
		instructions="Be helpful.",
		temperature=0.2,
		context_strategy="FIFO",
		history_limit=10,
		agent_knowledge=[],
		enable_memory=0,
		max_turns=8,
		desktop_access_cli="off",
	)
	base.update(kw)
	return SimpleNamespace(**base)


def run_doc(**kw):
	base = dict(
		name="RUN-1", agent="Helper", conversation="CONV-1", provider=None, model=None, run_kind="agent"
	)
	base.update(kw)
	return SimpleNamespace(**base)


HTTP_TOOL = {
	"tool_name": "fetch weather",
	"types": "GET",
	"description": "Weather",
	"params": json.dumps({"type": "object", "properties": {"city": {"type": "string"}}}),
}
PY_TOOL = {"tool_name": "run_python", "types": "Code Execution", "requires_confirmation": 1, "params": None}
WRITE_TOOL = {"tool_name": "create_todo", "types": "Create Document", "params": "{}"}


class TestValidation(unittest.TestCase):
	def test_v1_fixture_round_trip(self):
		data = fixture("manifest_v1_0.json")
		self.assertEqual(m.ExecutionManifest.from_dict(data).to_dict(), data)

	def test_schema_file_matches_validator(self):
		schema = json.loads((CORE / "manifest.schema.json").read_text())
		try:
			import jsonschema
		except ImportError:
			self.skipTest("jsonschema not installed")
		jsonschema.validate(fixture("manifest_v1_0.json"), schema)
		jsonschema.validate(fixture("manifest_v1_7_future.json"), schema)
		with self.assertRaises(jsonschema.ValidationError):
			jsonschema.validate(fixture("manifest_v2_0.json"), schema)

	def test_forward_compat_unknown_minor_fields_ignored(self):
		parsed = m.ExecutionManifest.from_dict(fixture("manifest_v1_7_future.json"))
		self.assertEqual(parsed.attempt, 2)
		self.assertEqual(parsed.tools[0].name, "get_doc")
		self.assertNotIn("future_top_level", parsed.to_dict())

	def test_unknown_major_rejected(self):
		with self.assertRaisesRegex(m.ManifestError, "major"):
			m.validate(fixture("manifest_v2_0.json"))

	def test_invalid_inputs(self):
		good = fixture("manifest_v1_0.json")
		cases = {
			"bad version": {"manifest_version": "one"},
			"no run": {"run_id": ""},
			"attempt 0": {"attempt": 0},
			"attempt bool": {"attempt": True},
			"no model": {"model": {"provider": "x"}},
			"tool name": {"tools": [{"name": "bad name!"}]},
			"dup tool": {"tools": [{"name": "a"}, {"name": "a"}]},
			"effect": {"tools": [{"name": "a", "effect_class": "nuke"}]},
			"approval": {"policies": {"approval_mode": "maybe"}},
			"cred kind": {"credential_ref": {"kind": "raw_key"}},
		}
		for label, patch in cases.items():
			with self.subTest(label), self.assertRaises(m.ManifestError):
				m.validate({**good, **patch})

	def test_size_cap(self):
		data = fixture("manifest_v1_0.json")
		data["context"]["inline_messages"] = ["a" * (m.MAX_MANIFEST_BYTES + 1)]
		with self.assertRaisesRegex(m.ManifestError, "1 MB"):
			m.validate(data)


class TestSecrets(unittest.TestCase):
	def test_secret_values_and_keys_detected(self):
		for bad in (
			{"model": {"params": {"api_key": "abc"}}},
			{"x": "sk-abcdefghijklmnopqrstuvwxyz"},
			{"x": ["Bearer abcdefghijklmnopqrstuvwx"]},
			{"headers": {"Authorization": "Basic Zm9vOmJhcg=="}},
		):
			with self.subTest(bad), self.assertRaises(m.ManifestError):
				m.assert_no_secrets(bad)

	def test_refs_and_schema_property_names_allowed(self):
		m.assert_no_secrets(
			{
				"credential_ref": {"kind": "huf_secret", "id": "AI Provider/OpenAI"},
				"callback": {"run_token_ref": "Agent Run/R1"},
				"tools": [{"json_schema": {"properties": {"password": {"type": "string"}}}}],
			}
		)

	def test_sign_refuses_secret(self):
		data = fixture("manifest_v1_0.json")
		data["model"]["params"]["api_key"] = "sk-live-000000000000000000"
		with self.assertRaises(m.ManifestError):
			m.sign(data, KEY, 1, "runner-a", now=NOW)


class TestSigning(unittest.TestCase):
	def setUp(self):
		self.env = m.sign(fixture("manifest_v1_0.json"), KEY, 1, "runner-a", now=NOW, nonce="n1")

	def test_verify_ok(self):
		parsed = m.verify(self.env, {1: KEY}, "runner-a", now=NOW + 10)
		self.assertEqual(parsed.run_id, "RUN-0001")

	def test_any_field_mutation_fails(self):
		for section in ("manifest", "header"):
			for path in leaf_paths(self.env[section]):
				env = copy.deepcopy(self.env)
				mutate(env[section], path)
				with self.subTest(section=section, path=path), self.assertRaises(m.ManifestError):
					m.verify(env, {1: KEY, 2: KEY}, "runner-a", now=NOW + 10)

	def test_wrong_runner(self):
		with self.assertRaisesRegex(m.ManifestError, "runner"):
			m.verify(self.env, {1: KEY}, "runner-b", now=NOW)

	def test_expired(self):
		with self.assertRaisesRegex(m.ManifestError, "expired"):
			m.verify(self.env, {1: KEY}, "runner-a", now=NOW + m.DEFAULT_TTL_S)

	def test_replay_rejected(self):
		cache = m.InMemoryReplayCache(clock=lambda: NOW)
		m.verify(self.env, {1: KEY}, "runner-a", replay_cache=cache, now=NOW)
		with self.assertRaisesRegex(m.ManifestError, "replay"):
			m.verify(self.env, {1: KEY}, "runner-a", replay_cache=cache, now=NOW)

	def test_unknown_kid_and_wrong_key(self):
		with self.assertRaisesRegex(m.ManifestError, "kid"):
			m.verify(self.env, {2: KEY}, "runner-a", now=NOW)
		with self.assertRaisesRegex(m.ManifestError, "signature"):
			m.verify(self.env, {1: m.derive_key("other", 1)}, "runner-a", now=NOW)

	def test_key_rotation_overlap(self):
		k2 = m.derive_key("site-encryption-key", 2)
		self.assertNotEqual(k2, KEY)
		m.verify(self.env, {2: k2, 1: KEY}, "runner-a", now=NOW)


class TestImportGuard(unittest.TestCase):
	def test_core_has_no_frappe_import(self):
		for py in CORE.glob("*.py"):
			for node in ast.walk(ast.parse(py.read_text())):
				names = []
				if isinstance(node, ast.Import):
					names = [a.name for a in node.names]
				elif isinstance(node, ast.ImportFrom):
					names = [node.module or ""]
				for n in names:
					self.assertFalse(n.split(".")[0] == "frappe", f"{py.name} imports {n}")


class TestBuilder(unittest.TestCase):
	def build(self, run=None, agent=None, tools=None, **kw):
		data = build_manifest_from_docs(run or run_doc(), agent or agent_doc(), tools or [], **kw)
		m.validate(data)
		m.assert_no_secrets(data)
		m.verify(m.sign(data, KEY, 1, "r", now=NOW), {1: KEY}, "r", now=NOW)
		return data

	def test_no_tools_agent(self):
		data = self.build()
		self.assertEqual(data["tools"], [])
		self.assertEqual(data["credential_ref"], {"kind": "huf_secret", "id": "AI Provider/OpenAI"})
		self.assertEqual(data["agent"]["instructions_hash"], m.sha256_hex("Be helpful."))
		self.assertNotIn("Be helpful.", json.dumps(data))
		self.assertEqual(data["context"]["history_ref"], "Agent Conversation/CONV-1")
		self.assertEqual(data["model"]["params"], {"temperature": 0.2})

	def test_http_and_python_tools(self):
		data = self.build(tools=[HTTP_TOOL, PY_TOOL, WRITE_TOOL])
		names = [t["name"] for t in data["tools"]]
		self.assertEqual(names, ["fetch_weather", "run_python", "create_todo"])
		self.assertEqual([t["effect_class"] for t in data["tools"]], ["read", "external", "write"])
		self.assertEqual(data["tools"][1]["json_schema"], {"type": "object", "properties": {}})
		self.assertTrue(data["tools"][1]["requires_approval"])
		self.assertEqual(data["policies"]["approval_mode"], "ask")

	def test_desktop_pinned_and_prompt_cache_are_local_only(self):
		data = self.build(agent=agent_doc(desktop_access_cli="ask", prompt_cache_mode="Advanced"))
		self.assertEqual(data["local_only"]["desktop_pin"], {"desktop_access_cli": "ask"})
		self.assertEqual(data["local_only"]["prompt_cache"], {"prompt_cache_mode": "Advanced"})

	def test_orchestration_child(self):
		data = self.build(
			run=run_doc(
				is_child=1,
				parent_run="RUN-0",
				run_kind="orchestrator",
				budget_deadline_at="2026-12-01 10:00:00",
				model="gpt-4o",
				provider="Anthropic",
			)
		)
		self.assertTrue(data["agent"]["config"]["is_child"])
		self.assertEqual(data["trace"]["parent_span"], "RUN-0")
		self.assertEqual(data["budget"]["deadline_at"], "2026-12-01 10:00:00")
		self.assertEqual((data["model"]["provider"], data["model"]["model"]), ("Anthropic", "gpt-4o"))

	def test_knowledge_memory_and_profile(self):
		agent = agent_doc(
			agent_knowledge=[{"knowledge_source": "KB1"}], enable_memory=1, memory_policy="Default"
		)
		profile = SimpleNamespace(
			approval_mode="Never Allow", network_policy="egress-none", isolation_tier="Restricted"
		)
		data = self.build(agent=agent, tools=[HTTP_TOOL], profile=profile, attempt=3)
		self.assertEqual(data["context"]["knowledge_refs"], ["KB1"])
		self.assertEqual(data["context"]["memory_refs"], ["memory_policy:Default"])
		self.assertEqual(data["policies"]["approval_mode"], "always")
		self.assertEqual(data["policies"]["network_policy_id"], "egress-none")
		self.assertEqual(data["tools"][0]["tier"], "Restricted")
		self.assertEqual(data["attempt"], 3)

	def test_secret_in_tool_description_rejected(self):
		bad = {**HTTP_TOOL, "description": "use key sk-abcdefghijklmnopqrstuvwxyz"}
		with self.assertRaises(m.ManifestError):
			build_manifest_from_docs(run_doc(), agent_doc(), [bad])

	def test_profile_approval_mapping(self):
		for raw, want in (("Auto Approve", "none"), ("Ask Every Time", "ask"), ("Never Allow", "always")):
			data = self.build(profile=SimpleNamespace(approval_mode=raw))
			self.assertEqual(data["policies"]["approval_mode"], want, raw)

	def test_secret_in_ref_value_detected(self):
		with self.assertRaises(m.ManifestError):
			m.assert_no_secrets({"callback": {"run_token_ref": "sk-abcdefghijklmnopqrstuvwxyz"}})

	def test_verify_malformed_header_raises_manifest_error(self):
		env = m.sign(fixture("manifest_v1_0.json"), KEY, 1, "runner-a", now=NOW)
		for field, bad in (("kid", [1]), ("kid", "1"), ("expires_at", "soon"), ("expires_at", None)):
			e = copy.deepcopy(env)
			e["header"][field] = bad
			with self.subTest(field=field, bad=bad), self.assertRaises(m.ManifestError):
				m.verify(e, {1: KEY}, "runner-a", now=NOW)

	def test_effect_class_flags(self):
		self.assertEqual(effect_class_for({"types": "Custom Function", "is_read_only": 1}), "read")
		self.assertEqual(effect_class_for({"types": "Custom Function"}), "unknown")
		self.assertEqual(effect_class_for({"types": "App Provided", "is_outbound": 1}), "external")
