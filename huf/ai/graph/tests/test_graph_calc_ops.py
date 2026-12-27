"""Arithmetic, date and number-format transform ops: exact decimals, total functions, typed failures."""

import unittest

from huf.ai.graph import transforms as T


def run(op, **input):
	return T.run_transform(op, input)


class TestMath(unittest.TestCase):
	def test_money_adds_exactly(self):
		self.assertEqual(run("math", operation="add", values=[0.1, 0.2]).value, 0.3)
		self.assertEqual(run("math", operation="add", values=["1,200.50", 99.5]).value, 1300)

	def test_price_times_quantity_and_division(self):
		self.assertEqual(run("math", operation="multiply", values=[12.5, 3], decimals=2).value, 37.5)
		self.assertEqual(run("math", operation="divide", values=[10, 4]).value, 2.5)
		self.assertEqual(run("math", operation="divide", values=[10, 3], decimals=2).value, 3.33)
		self.assertEqual(run("math", operation="subtract", values=[100, 30, 5]).value, 65)
		self.assertEqual(run("math", operation="modulo", values=[10, 4]).value, 2)
		self.assertEqual((run("math", operation="min", values=[3, 1, 2]).value, run("math", operation="max", values=[3, 1, 2]).value), (1, 3))

	def test_rounding_is_half_up(self):
		self.assertEqual(run("math", operation="round", value=2.5).value, 3)
		self.assertEqual(run("math", operation="round", value=1.005, decimals=2).value, 1.01)
		self.assertEqual((run("math", operation="floor", value=-1.2).value, run("math", operation="ceil", value=1.2).value), (-2, 2))
		self.assertEqual(run("math", operation="abs", value=-4).value, 4)

	def test_bad_input_is_a_typed_failure_never_an_exception(self):
		for bad in (
			{"operation": "divide", "values": [1, 0]},
			{"operation": "add", "values": [1, "x"]},
			{"operation": "add", "values": [True, 1]},
			{"operation": "add", "values": []},
			{"operation": "divide", "values": [1]},
			{"operation": "power", "values": [1, 2]},
			{"operation": "add", "values": [1e15, 1e15]},
			{"operation": "add", "values": [1], "decimals": 99},
			{"operation": "round"},
		):
			result = run("math", **bad)
			self.assertFalse(result.ok, bad)
			self.assertEqual(result.error.code, T.ERR_BAD_INPUT, bad)


class TestDates(unittest.TestCase):
	def test_date_add(self):
		self.assertEqual(run("date_add", date="2026-12-25", days=3).value, "2026-12-28")
		self.assertEqual(run("date_add", date="2026-12-25", weeks=1, days=-1).value, "2026-12-31")
		self.assertEqual(run("date_add", date="2026-01-31", months=1).value, "2026-02-28")
		self.assertEqual(run("date_add", date="2026-12-25", months=-12).value, "2025-12-25")
		self.assertEqual(run("date_add", date="2026-12-25 10:00:00", hours=5).value, "2026-12-25T15:00:00")
		self.assertEqual(run("date_add", date="2026-12-25", hours=30).value, "2026-12-26T06:00:00")

	def test_date_add_refuses_what_is_not_a_date(self):
		for bad in ({"date": "tomorrow"}, {"date": ""}, {"date": 5}, {"date": "2026-12-25", "days": "x"}, {"date": "2026-12-25", "months": 1.5}, {"date": "9999-12-31", "days": 5}):
			result = run("date_add", **bad)
			self.assertFalse(result.ok, bad)

	def test_date_diff(self):
		self.assertEqual(run("date_diff", **{"from": "2026-12-25", "to": "2026-12-28"}).value, 3)
		self.assertEqual(run("date_diff", **{"from": "2026-12-28", "to": "2026-12-25"}).value, -3)
		self.assertEqual(run("date_diff", **{"from": "2026-12-25 10:00", "to": "2026-12-25 12:30", "unit": "minutes"}).value, 150)
		self.assertFalse(run("date_diff", **{"from": "2026-12-25", "to": "x"}).ok)
		self.assertFalse(run("date_diff", **{"from": "2026-12-25", "to": "2026-12-26", "unit": "years"}).ok)
		self.assertFalse(run("date_diff", **{"from": "2026-12-25T00:00:00+04:00", "to": "2026-12-26"}).ok)

	def test_format_date(self):
		self.assertEqual(run("format_date", date="2026-12-25").value, "25 Dec 2026")
		self.assertEqual(run("format_date", date="2026-12-25 18:30", format="%H:%M").value, "18:30")
		self.assertFalse(run("format_date", date="nope").ok)


class TestFormatNumber(unittest.TestCase):
	def test_money(self):
		self.assertEqual(run("format_number", value=1234.5, prefix="AED ").value, "AED 1,234.50")
		self.assertEqual(run("format_number", value="86", decimals=0, suffix=" AED").value, "86 AED")
		self.assertEqual(run("format_number", value=1234567.891, decimals=1, thousands=False).value, "1234567.9")
		self.assertEqual(run("format_number", value=-5).value, "-5.00")
		self.assertEqual(run("format_number", value=-0.001).value, "0.00")
		self.assertEqual(run("format_number", value=2.675, decimals=2).value, "2.68")

	def test_refuses_what_is_not_a_number(self):
		for bad in ("abc", None, True, [1], float("nan")):
			self.assertFalse(run("format_number", value=bad).ok, bad)


if __name__ == "__main__":
	unittest.main()
