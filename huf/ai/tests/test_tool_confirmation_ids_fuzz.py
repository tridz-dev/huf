# Track-Item: det-edge-hunt
"""Args-hash stability for tool confirmations (pure; the HMAC key is patched, no site/DB)."""

import json
import random
import unittest
from datetime import datetime
from unittest.mock import patch

from huf.ai.tool_confirmation import hashing as h

KEY = b"unit-test-key"
SEED = 2024


def _rand_args(rng, depth=0):
	out = {}
	for i in range(rng.randint(0, 6)):
		k = rng.choice(["a", "b", "ключ", "kéy", "k y", "k/y", f"k{i}", "\U0001f600"])
		kind = rng.choice(["int", "float", "str", "bool", "none", "list", "dict"])
		if kind == "int":
			v = rng.randint(-5, 10**12)
		elif kind == "float":
			v = rng.choice([0.5, -1.25, 1e-9, 3.0, 1e22])
		elif kind == "str":
			v = rng.choice(["", "x", "‮rl", "nul\x00", "\U0001f600" * 3, "long" * 500])
		elif kind == "bool":
			v = rng.random() < 0.5
		elif kind == "none":
			v = None
		elif kind == "list":
			v = [rng.randint(0, 3) for _ in range(rng.randint(0, 4))]
		else:
			v = _rand_args(rng, depth + 1) if depth < 2 else {}
		out[k] = v
	return out


def _shuffled(d, rng):
	items = list(d.items())
	rng.shuffle(items)
	return {k: (_shuffled(v, rng) if isinstance(v, dict) else v) for k, v in items}


class TestArgsHash(unittest.TestCase):
	def setUp(self):
		p = patch.object(h, "_hmac_key", return_value=KEY)
		p.start()
		self.addCleanup(p.stop)

	def test_key_order_independent_seeded(self):
		rng = random.Random(SEED)
		for _ in range(300):
			a = _rand_args(rng)
			self.assertEqual(h.args_hash(a), h.args_hash(_shuffled(a, rng)))

	def test_survives_json_round_trip_as_stored_in_raw_args(self):
		rng = random.Random(SEED)
		for _ in range(300):
			a = _rand_args(rng)
			stored = json.loads(json.dumps(a, default=str))
			self.assertTrue(h.verify_args_hash(stored, h.args_hash(a)), a)

	def test_int_vs_float_are_distinct_but_each_stable(self):
		self.assertNotEqual(h.args_hash({"n": 1}), h.args_hash({"n": 1.0}))
		self.assertEqual(h.args_hash({"n": 1.0}), h.args_hash(json.loads(json.dumps({"n": 1.0}))))

	def test_any_value_change_changes_hash(self):
		base = {"doctype": "ToDo", "name": "T-1", "n": [1, 2], "x": {"y": "z"}}
		seen = {h.args_hash(base)}
		for mutated in ({**base, "name": "T-2"}, {**base, "n": [2, 1]}, {**base, "x": {"y": "Z"}}, {**base, "extra": None},
						{k: v for k, v in base.items() if k != "n"}):
			hv = h.args_hash(mutated)
			self.assertNotIn(hv, seen)
			seen.add(hv)

	def test_transient_args_ignored_and_input_not_mutated(self):
		a = {"x": 1, "ignore_permissions": True}
		self.assertEqual(h.args_hash(a), h.args_hash({"x": 1}))
		self.assertEqual(a, {"x": 1, "ignore_permissions": True})
		self.assertEqual(h.canonical_args(None), {})

	def test_none_and_empty_are_equal(self):
		self.assertEqual(h.args_hash(None), h.args_hash({}))

	def test_unserialisable_values_hash_via_str(self):
		d = datetime(2026, 1, 2, 3, 4, 5)
		self.assertEqual(h.args_hash({"when": d}), h.args_hash({"when": str(d)}))
		h.args_hash({"s": {1, 2}})  # must not raise

	def test_verify_rejects_bad_expected_values(self):
		good = h.args_hash({"a": 1})
		self.assertTrue(h.verify_args_hash({"a": 1}, good))
		for bad in (None, "", "0" * 64, good.upper(), good[:-1], good + "0", 0, []):
			self.assertFalse(h.verify_args_hash({"a": 1}, bad), repr(bad))

	def test_different_site_key_changes_hash(self):
		a = h.args_hash({"a": 1})
		with patch.object(h, "_hmac_key", return_value=b"other"):
			self.assertNotEqual(a, h.args_hash({"a": 1}))
			self.assertFalse(h.verify_args_hash({"a": 1}, a))

	def test_huge_args_hash_is_fixed_length(self):
		big = {"blob": "x" * 5_000_000}
		self.assertEqual(len(h.args_hash(big)), 64)


class TestIsoUtc(unittest.TestCase):
	def test_empty(self):
		for v in (None, "", 0):
			self.assertIsNone(h.iso_utc(v))

	def test_aware_datetime_converted_to_utc(self):
		import pytz

		dt = pytz.timezone("Asia/Kolkata").localize(datetime(2026, 1, 1, 12, 0, 0, 999))
		self.assertEqual(h.iso_utc(dt), "2026-01-01T06:30:00+00:00")


if __name__ == "__main__":
	unittest.main()
