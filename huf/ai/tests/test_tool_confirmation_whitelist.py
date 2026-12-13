"""Regression: the API functions of tool_confirmation must stay whitelisted (a displaced decorator made
decide return 403 for every Approve/Deny)."""

import pytest

from huf.ai import tool_confirmation as tc
import frappe


@pytest.mark.parametrize("name", ["get_pending", "decide"])
def test_api_function_is_whitelisted(name):
	fn = getattr(tc, name)
	assert fn in frappe.whitelisted, f"{name} lost its @frappe.whitelist decorator"


def test_decide_is_post_only_and_helpers_are_not_exposed():
	assert tc.decide in frappe.whitelisted
	assert frappe.allowed_http_methods_for_whitelisted_func[tc.decide] == ["POST"]
	assert tc._row_visible not in frappe.whitelisted
