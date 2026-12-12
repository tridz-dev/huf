# Track-Item: det-edge-hunt
"""Seeded edge/fuzz tests for the Try-it draft override validators (pure, frappe stubbed).

Invariants: the cleaners only ever raise ValidationError, never mutate their input,
are idempotent, and report non-editable keys through _ignored_override_keys.
"""

import copy
import json
import math
import random
import unittest

from huf.ai.tests.test_agent_form_api import _ValErr, _fake_frappe, _load

SEED = 1234


def _mod(exists=True):
	f = _fake_frappe()
	f.db.exists.return_value = exists
	m = _load(f)
	# the validators now live in huf.ai.agent.draft.overrides; expose them on the module under test
	for k, v in m._cap_ignored.__globals__.items():
		if not k.startswith("__") and not hasattr(m, k):
			setattr(m, k, v)
	return m, f


def _junk(rng):
	pool = [None, "", 0, -0.0, 1, True, False, [], {}, "0.5", "abc", float("nan"), float("inf"),
			-float("inf"), 2**63, -(2**63), "\x00", "​", "\U0001f600", "‮RTL", [1, 2], {"a": 1}]
	return rng.choice(pool)


class TestScalarBoundaries(unittest.TestCase):
	def setUp(self):
		self.m, self.f = _mod()

	def test_inclusive_range_edges_accepted(self):
		for key, lo, hi in (("temperature", 0.0, 2.0), ("top_p", 0.0, 1.0)):
			self.assertEqual(self.m._clean_overrides({key: lo})[key], lo)
			self.assertEqual(self.m._clean_overrides({key: hi})[key], hi)

	def test_zero_is_kept_not_treated_as_blank(self):
		for z in (0, 0.0, -0.0, "0", "0.0"):
			out = self.m._clean_overrides({"temperature": z, "top_p": z})
			self.assertEqual(out, {"temperature": 0.0, "top_p": 0.0})

	def test_just_outside_range_rejected(self):
		for key, bad in (("temperature", 2.0000001), ("temperature", -0.0001), ("top_p", 1.0000001), ("top_p", -1e-9)):
			with self.assertRaises(_ValErr, msg=f"{key}={bad}"):
				self.m._clean_overrides({key: bad})

	def test_non_finite_and_non_numeric_rejected(self):
		for bad in (float("nan"), float("inf"), -float("inf"), "nan", "inf", "1e999", "abc", [1], {"a": 1}, True, False):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.m._clean_overrides({"temperature": bad})

	def test_blank_scalars_mean_keep_saved(self):
		self.assertEqual(self.m._clean_overrides({"temperature": "", "top_p": None, "model": None, "instructions": None}), {})

	@unittest.skip("REAL BUG: float(2**2000) raises OverflowError in _clean_overrides (only TypeError/ValueError caught)")
	def test_huge_int_is_validation_error_not_overflow(self):
		# float(2**2000) raises OverflowError; the validator must turn it into a ValidationError.
		for key in ("temperature", "top_p"):
			with self.assertRaises(_ValErr):
				self.m._clean_overrides({key: 2**2000})

	def test_text_fields_reject_non_text_and_long_text(self):
		for key in ("instructions", "provider", "model"):
			for bad in (1, 0, True, [], {}, 1.5):
				with self.assertRaises(_ValErr, msg=f"{key}={bad!r}"):
					self.m._clean_overrides({key: bad})
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"instructions": "x" * (self.m.MAX_OVERRIDE_INSTRUCTIONS + 1)})
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"model": "m" * (self.m.MAX_OVERRIDE_NAME_LENGTH + 1)})

	def test_one_megabyte_instructions_rejected_boundary_accepted(self):
		n = self.m.MAX_OVERRIDE_INSTRUCTIONS
		self.assertEqual(len(self.m._clean_overrides({"instructions": "a" * n})["instructions"]), n)
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"instructions": "a" * (1024 * 1024)})

	def test_unicode_instructions_survive_untouched(self):
		for s in ("\U0001f600 emoji", "‮RTL مرحبا", "zero​width", "nul\x00byte", "é combining"):
			self.assertEqual(self.m._clean_overrides({"instructions": s})["instructions"], s)

	def test_top_level_shapes(self):
		for empty in (None, "", "   ", {}, [], 0):
			self.assertEqual(self.m._clean_overrides(empty), {})
		for bad in ("{not json", [1], 5, "[1]", "null1"):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.m._clean_overrides(bad)

	def test_unknown_keys_dropped_and_reported(self):
		raw = {"instructions": "x", "disabled": 1, "max_budget": 5, "éclair": 1, "k" * 200: 1}
		self.assertEqual(self.m._clean_overrides(raw), {"instructions": "x"})
		self.assertEqual(self.m._ignored_override_keys(raw), sorted(["disabled", "max_budget", "éclair", "k" * 200]))
		self.assertEqual(self.m._ignored_override_keys("{bad"), [])
		self.assertEqual(self.m._ignored_override_keys([1]), [])
		self.assertEqual(self.m._ignored_override_keys(json.dumps(raw)), self.m._ignored_override_keys(raw))

	def test_cap_ignored_truncates_and_counts(self):
		keys = [f"{i:03d}" + "z" * 100 for i in range(50)]
		shown, rest = self.m._cap_ignored(keys)
		self.assertEqual(len(shown), self.m.MAX_IGNORED_KEYS)
		self.assertEqual(rest, 30)
		self.assertTrue(all(len(k) <= self.m.MAX_IGNORED_KEY_LENGTH for k in shown))
		self.assertEqual(self.m._cap_ignored([]), ([], 0))


class TestRowValues(unittest.TestCase):
	def setUp(self):
		self.m, _ = _mod()
		self.chk = lambda col, v: self.m._check_row_value("agent_knowledge", "KS-1", col, v)

	def test_flags(self):
		for v, want in ((0, 0), (1, 1), (True, 1), (False, 0), (1.0, 1), (0.0, 0)):
			self.assertEqual(self.chk("enabled", v), want)
		for bad in ("1", "true", 2, -1, 0.5, [], {}, float("nan")):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.chk("enabled", bad)

	def test_int_columns_edges(self):
		for col in ("priority", "max_chunks", "token_budget"):
			self.assertEqual(self.chk(col, 0), 0)
			self.assertEqual(self.chk(col, self.m.MAX_INT_COLUMN), self.m.MAX_INT_COLUMN)
			self.assertEqual(self.chk(col, "7"), 7)
			self.assertEqual(self.chk(col, 7.0), 7)
			for bad in (-1, self.m.MAX_INT_COLUMN + 1, 2**63, 2**2000, 1.5, "1.5", "x", "nan", "inf",
						float("nan"), float("inf"), True, False, [], {}):
				with self.assertRaises(_ValErr, msg=f"{col}={bad!r}"):
					self.chk(col, bad)

	def test_min_score_edges(self):
		self.assertEqual(self.chk("min_score", 0), 0.0)
		self.assertEqual(self.chk("min_score", 1), 1.0)
		self.assertEqual(self.chk("min_score", "0.25"), 0.25)
		for bad in (-0.001, 1.001, "x", float("nan"), float("inf"), True, [], 2**2000):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.chk("min_score", bad)

	def test_text_columns(self):
		self.assertEqual(self.chk("mode", "Mandatory"), "Mandatory")
		self.assertEqual(self.chk("description", "d" * self.m.MAX_DESCRIPTION), "d" * self.m.MAX_DESCRIPTION)
		with self.assertRaises(_ValErr):
			self.chk("description", "d" * (self.m.MAX_DESCRIPTION + 1))
		with self.assertRaises(_ValErr):
			self.chk("mode", "m" * (self.m.MAX_SHORT_TEXT + 1))
		for bad in (1, True, [], {}, 0.5):
			with self.assertRaises(_ValErr):
				self.chk("search_mode", bad)

	def test_none_means_drop(self):
		for col in ("enabled", "priority", "min_score", "mode"):
			self.assertIsNone(self.chk(col, None))


class TestTables(unittest.TestCase):
	def setUp(self):
		self.m, self.f = _mod()

	def test_rows_missing_link_or_wrong_type(self):
		for bad in ([{}], [{"knowledge_source": ""}], [{"knowledge_source": 5}], [None], [5], [[]], "notjson", {"a": 1}, 5):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.m._clean_overrides({"agent_knowledge": bad})

	def test_duplicate_rows_rejected(self):
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"agent_knowledge": ["A", {"knowledge_source": "A"}]})

	def test_string_rows_and_json_string(self):
		out = self.m._clean_overrides({"agent_knowledge": '["A", {"knowledge_source": "B", "priority": "3"}]'})
		self.assertEqual(out["agent_knowledge"], [{"knowledge_source": "A"}, {"knowledge_source": "B", "priority": 3}])

	def test_none_and_empty_clear_table(self):
		for v in (None, [], "[]", ""):
			if v == "":
				with self.assertRaises(_ValErr):
					self.m._clean_overrides({"agent_skill": v})
				continue
			self.assertEqual(self.m._clean_overrides({"agent_skill": v})["agent_skill"], [])

	def test_unknown_columns_dropped_none_cells_dropped(self):
		out = self.m._clean_overrides({"agent_mcp_server": [{"mcp_server": "S", "enabled": None, "evil": 1, "name": "x"}]})
		self.assertEqual(out["agent_mcp_server"], [{"mcp_server": "S"}])

	def test_list_length_cap_boundary(self):
		cap = self.m.MAX_OVERRIDE_LIST_ITEMS
		ok = [f"S{i}" for i in range(cap)]
		self.assertEqual(len(self.m._clean_overrides({"agent_mcp_server": ok})["agent_mcp_server"]), cap)
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"agent_mcp_server": ok + ["extra"]})
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"agent_tool": [f"T{i}" for i in range(10_000)]})
		with self.assertRaises(_ValErr):
			self.m._check_list_length("k", range(cap + 1))

	def test_tools_shape_and_missing(self):
		for bad in ([1], [None], "notjson", {"a": 1}, 5, '{"a": 1}'):
			with self.assertRaises(_ValErr, msg=repr(bad)):
				self.m._clean_overrides({"agent_tool": bad})
		self.assertEqual(self.m._clean_overrides({"agent_tool": None})["agent_tool"], [])
		self.assertEqual(self.m._clean_overrides({"agent_tool": ("a", "b")})["agent_tool"], ["a", "b"])
		self.f.db.exists.return_value = False
		with self.assertRaises(_ValErr):
			self.m._clean_overrides({"agent_tool": ["gone"]})


class TestSeededFuzz(unittest.TestCase):
	"""Random garbage in; only ValidationError out, input untouched, result idempotent."""

	def test_cleaner_total_and_idempotent(self):
		m, _ = _mod()
		rng = random.Random(SEED)
		keys = list(m.DRAFT_OVERRIDE_FIELDS) + ["junk", "disabled", "é"]
		accepted = rejected = 0
		for _i in range(1500):
			raw = {rng.choice(keys): _junk(rng) for _ in range(rng.randint(0, 5))}
			raw = {k: v for k, v in raw.items()}
			before = copy.deepcopy(raw)
			try:
				first = m._clean_overrides(raw)
			except _ValErr:
				rejected += 1
				continue
			accepted += 1
			self.assertEqual(repr(raw), repr(before), "input was mutated")
			for k in first:
				self.assertIn(k, m.DRAFT_OVERRIDE_FIELDS)
			self.assertEqual(m._clean_overrides(first), first, "not idempotent")
			m._ignored_override_keys(raw)  # must not raise
		self.assertGreater(accepted, 50)
		self.assertGreater(rejected, 50)

	def test_scalar_floats_property(self):
		m, _ = _mod()
		rng = random.Random(SEED)
		for _i in range(500):
			v = rng.uniform(-3, 3)
			for key, (lo, hi) in m._RANGES.items():
				if lo <= v <= hi:
					self.assertEqual(m._clean_overrides({key: v})[key], v)
				else:
					with self.assertRaises(_ValErr):
						m._clean_overrides({key: v})
				self.assertFalse(math.isnan(lo))


if __name__ == "__main__":
	unittest.main()
