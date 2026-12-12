"""Validate and coerce numeric field values that an LLM sends to document tools.

Frappe silently turns a non-numeric value in an Int/Float/Currency/Percent field into 0, so a
model sending "abc" would store 0 and report success. These helpers reject such values (and
NaN/Infinity, booleans, fractions for Int) with a message the model can act on, and coerce clean
numeric strings ("7", "1,200.5") to real numbers.
"""

import math
import re

import frappe

NUMERIC_FIELDTYPES = frozenset({"Int", "Float", "Currency", "Percent"})
# A comma is only accepted as thousands grouping ("1,200.5"); "1,5" or "1,2,3" are ambiguous and rejected.
_GROUPED_NUMBER = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")


def _coerce(field: str, fieldtype: str, value):
	err = f"Field '{field}' must be a number, got {value!r}."
	if isinstance(value, bool) or not isinstance(value, (int, float, str)):
		return None, err
	try:
		if isinstance(value, str):
			text = value.strip()
			if "," in text:
				if not _GROUPED_NUMBER.match(text):
					return None, err
				text = text.replace(",", "")
			num = float(text)
		else:
			num = float(value)
	except (ValueError, OverflowError):
		return None, err
	if not math.isfinite(num):
		return None, err
	if fieldtype == "Int":
		if num != int(num):
			return None, f"Field '{field}' must be a whole number, got {value!r}."
		return int(num), None
	return (int(value) if isinstance(value, int) else num), None


def coerce_numeric_values(doctype: str, values: dict) -> str | None:
	"""Validate numeric fields of `values` in place (child table rows included).

	Returns an error string for the first bad value, else None. Empty string and None are left
	alone (they mean "unset"). Valid numeric strings are replaced with numbers.
	"""
	if not isinstance(values, dict):
		return None
	try:
		meta = frappe.get_meta(doctype)
	except frappe.DoesNotExistError:
		return None
	except Exception:
		frappe.log_error(title="numeric_fields: get_meta failed", message=frappe.get_traceback())
		return None
	for field, value in list(values.items()):
		df = meta.get_field(field)
		if not df:
			continue
		if df.fieldtype in ("Table", "Table MultiSelect") and isinstance(value, list) and df.options:
			for row in value:
				if err := coerce_numeric_values(df.options, row):
					return f"{field}: {err}"
			continue
		if df.fieldtype not in NUMERIC_FIELDTYPES or value is None or value == "":
			continue
		coerced, err = _coerce(field, df.fieldtype, value)
		if err:
			return err
		values[field] = coerced
	return None
