# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Arithmetic, date and number-format operations for the graph transform registry.

Money, totals and date offsets (``total = price x quantity``, "three days after the pickup", ``AED 1,234.50``) used to need a
code step. These are total functions over plain values, like the other transform ops: no clock, no locale, no network
(``date_add`` works from the date it is given, never from "now"). Numbers are added as exact decimals, so ``0.1 + 0.2`` is ``0.3``;
a result that is a whole number comes back as an int. Anything that cannot be read as the type an op needs is a typed
``bad_input`` failure, never a silent wrong answer.

Bound to the registry by :func:`bind_calc_ops`, with the registry's result type and error code passed in (the same way as
``agg.ops``), so this module imports nothing from ``transforms``.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

MAX_ABS = Decimal("1e15")
MAX_VALUES = 1000
MAX_DECIMALS = 8
_TIME_UNITS = {"weeks": 604800, "days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}
_DIFF_UNITS = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}
MATH_OPERATIONS = ("add", "subtract", "multiply", "divide", "modulo", "min", "max", "abs", "round", "floor", "ceil")
_UNARY = ("abs", "round", "floor", "ceil")


def _number(value: Any) -> Decimal | None:
	"""A finite Decimal from an int, float or numeric text ("1,200.50" is allowed), else None."""
	if isinstance(value, bool) or value is None:
		return None
	if isinstance(value, str):
		value = value.strip().replace(",", "")
		if not value:
			return None
	try:
		number = Decimal(str(value))
	except (InvalidOperation, ValueError):
		return None
	return number if number.is_finite() and abs(number) <= MAX_ABS else None


def _out(number: Decimal, decimals: int | None = None):
	"""An int for a whole number, else a float; rounded half-up to ``decimals`` places when given."""
	if decimals is not None:
		number = number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
	return int(number) if number == number.to_integral_value() else float(number)


def _decimals(value: Any, op: str, default: int | None, result_cls, err: str):
	"""``(decimals, failure)``; ``None`` means no rounding."""
	if value is None or value == "":
		return default, None
	if isinstance(value, bool) or not isinstance(value, (int, float, str)) or not str(value).strip().lstrip("-").isdigit():
		return None, result_cls.failure(err, f"{op}: decimals must be a whole number from 0 to {MAX_DECIMALS}", op)
	places = int(str(value).strip())
	if not 0 <= places <= MAX_DECIMALS:
		return None, result_cls.failure(err, f"{op}: decimals must be a whole number from 0 to {MAX_DECIMALS}", op)
	return places, None


def _moment(value: Any) -> datetime | None:
	"""A datetime from an ISO date or date-time text (or a date / datetime), else None."""
	if isinstance(value, datetime):
		return value
	if isinstance(value, date):
		return datetime(value.year, value.month, value.day)
	if not isinstance(value, str) or not value.strip():
		return None
	try:
		return datetime.fromisoformat(value.strip())
	except ValueError:
		return None


def _add_months(moment: datetime, months: int) -> datetime:
	index = moment.year * 12 + moment.month - 1 + months
	year, month = divmod(index, 12)
	month += 1
	if not 1 <= year <= 9998:
		raise OverflowError
	return moment.replace(year=year, month=month, day=min(moment.day, calendar.monthrange(year, month)[1]))


def bind_calc_ops(result_cls, err_bad_input: str) -> dict[str, Any]:
	"""The calc ops, bound to the registry's ``TransformResult`` and ``bad_input`` code."""

	def bad(op: str, message: str):
		return result_cls.failure(err_bad_input, f"{op}: {message}", op)

	def op_math(input: dict, limits: Any):
		operation = input.get("operation")
		if operation not in MATH_OPERATIONS:
			return bad("math", f"operation must be one of {', '.join(MATH_OPERATIONS)}")
		decimals, failure = _decimals(input.get("decimals"), "math", None, result_cls, err_bad_input)
		if failure:
			return failure
		raw = [input.get("value")] if operation in _UNARY else input.get("values")
		if not isinstance(raw, list) or not raw or len(raw) > MAX_VALUES or (operation in ("divide", "modulo") and len(raw) < 2):
			return bad("math", "needs " + ("a value" if operation in _UNARY else "a list of numbers (two or more to divide)"))
		numbers = [_number(v) for v in raw]
		if any(n is None for n in numbers):
			return bad("math", "every value must be a number")
		try:
			if operation == "add":
				total = sum(numbers, Decimal(0))
			elif operation == "multiply":
				total = numbers[0]
				for n in numbers[1:]:
					total *= n
			elif operation in ("subtract", "divide", "modulo"):
				total = numbers[0]
				for n in numbers[1:]:
					if operation == "subtract":
						total -= n
					elif n == 0:
						return bad("math", "cannot divide by zero")
					elif operation == "divide":
						total /= n
					else:
						total %= n
			elif operation == "min":
				total = min(numbers)
			elif operation == "max":
				total = max(numbers)
			elif operation == "abs":
				total = abs(numbers[0])
			elif operation == "floor":
				total = numbers[0].to_integral_value(ROUND_FLOOR)
			elif operation == "ceil":
				total = numbers[0].to_integral_value(ROUND_CEILING)
			else:  # round (half up) to ``decimals`` places, whole numbers by default
				total = numbers[0].quantize(Decimal(1).scaleb(-(decimals or 0)), rounding=ROUND_HALF_UP)
		except InvalidOperation:
			return bad("math", "the result is not a number")
		if abs(total) > MAX_ABS:
			return bad("math", "the result is too large")
		return result_cls.success(_out(total, None if operation == "round" else decimals))

	def op_date_add(input: dict, limits: Any):
		moment = _moment(input.get("date"))
		if moment is None:
			return bad("date_add", "date must be an ISO date or date-time such as 2026-12-25 or 2026-12-25T10:00:00")
		offset = 0
		for unit, seconds in _TIME_UNITS.items():
			amount = _number(input.get(unit)) if input.get(unit) not in (None, "") else Decimal(0)
			if amount is None:
				return bad("date_add", f"{unit} must be a number")
			offset += amount * seconds
		months = input.get("months")
		months_n = _number(months) if months not in (None, "") else Decimal(0)
		if months_n is None or months_n != months_n.to_integral_value():
			return bad("date_add", "months must be a whole number")
		try:
			moment = _add_months(moment, int(months_n)) + timedelta(seconds=float(offset))
		except (OverflowError, ValueError):
			return bad("date_add", "the result is outside the supported dates")
		time_given = isinstance(input.get("date"), datetime) or (isinstance(input.get("date"), str) and len(input["date"].strip()) > 10)
		time_moved = any(input.get(u) not in (None, "", 0, "0") for u in ("hours", "minutes", "seconds"))
		return result_cls.success(moment.isoformat() if time_given or time_moved else moment.date().isoformat())

	def op_date_diff(input: dict, limits: Any):
		start, end = _moment(input.get("from")), _moment(input.get("to"))
		unit = input.get("unit") or "days"
		if start is None or end is None or unit not in _DIFF_UNITS:
			return bad("date_diff", f"needs from and to dates and a unit of {', '.join(_DIFF_UNITS)}")
		if (start.tzinfo is None) != (end.tzinfo is None):
			return bad("date_diff", "both dates must have a time zone, or neither")
		return result_cls.success(int((end - start).total_seconds() // _DIFF_UNITS[unit]) if end >= start else -int((start - end).total_seconds() // _DIFF_UNITS[unit]))

	def op_format_number(input: dict, limits: Any):
		number = _number(input.get("value"))
		if number is None:
			return bad("format_number", "value must be a number")
		decimals, failure = _decimals(input.get("decimals"), "format_number", 2, result_cls, err_bad_input)
		if failure:
			return failure
		thousands = input.get("thousands", True) not in (False, 0, "0", "false")
		text = format(number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP).copy_abs(), ",f" if thousands else "f")
		sign = "-" if number < 0 and float(text.replace(",", "")) != 0 else ""
		prefix, suffix = str(input.get("prefix") or ""), str(input.get("suffix") or "")
		return result_cls.success(f"{sign}{prefix}{text}{suffix}"[:200])

	def op_format_date(input: dict, limits: Any):
		moment = _moment(input.get("date"))
		pattern = input.get("format") or "%d %b %Y"
		if moment is None or not isinstance(pattern, str) or len(pattern) > 60:
			return bad("format_date", "needs an ISO date and an optional format such as %d %b %Y")
		try:
			return result_cls.success(moment.strftime(pattern))
		except ValueError:
			return bad("format_date", "the format could not be used")

	return {
		"math": op_math,
		"date_add": op_date_add,
		"date_diff": op_date_diff,
		"format_number": op_format_number,
		"format_date": op_format_date,
	}
