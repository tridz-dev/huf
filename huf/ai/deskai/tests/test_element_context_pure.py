"""Pure tests for deskai.tools.element_context sanitizers."""

import pytest

from huf.ai.deskai.tools import element_context as ec


@pytest.mark.parametrize("name", ["password", "api_key", "ApiKey", "auth_header", "access_key", "private_key", "client_secret", "token"])
def test_secret_fieldnames_masked(name):
	out = ec.sanitize_element({"kind": "field", "fieldname": name, "value": "hunter2", "text": "hunter2"})
	assert out["value"] == ec.MASK == "***" and out["text"] == "***"


def test_password_fieldtype_masked_but_empty_value_stays_empty():
	assert ec.sanitize_element({"fieldtype": "Password", "value": "x"})["value"] == "***"
	assert ec.sanitize_element({"fieldtype": "Password", "value": ""})["value"] == ""


def test_report_cell_secret_label_masked_only_for_cell_kinds():
	assert ec.sanitize_element({"kind": "report_cell", "label": "api_key", "value": "v"})["value"] == "***"
	assert ec.sanitize_element({"kind": "other", "label": "api_key", "value": "v"})["value"] == "v"


def test_plain_field_untouched_unknown_keys_dropped_and_strings_capped():
	out = ec.sanitize_element({"fieldname": "title", "value": "a" * 900, "evil": "x", "text": 5})
	assert out == {"fieldname": "title", "value": "a" * ec.MAX_STRING, "text": 5}


def test_nested_value_drops_element_and_non_mapping_or_empty_is_none():
	assert ec.sanitize_element({"value": {"a": 1}}) is None
	assert ec.sanitize_element({"value": [1]}) is None
	assert ec.sanitize_element("x") is None
	assert ec.sanitize_element({"unknown": 1}) is None


def test_elements_capped_filtered_and_non_list_empty():
	raw = [{"label": str(i)} for i in range(ec.MAX_ELEMENTS + 4)]
	assert len(ec.sanitize_elements(raw)) == ec.MAX_ELEMENTS
	assert ec.sanitize_elements([{"value": {}}, "x", {"label": "ok"}]) == [{"label": "ok"}]
	assert ec.sanitize_elements({"label": "x"}) == [] and ec.sanitize_elements(None) == []


def test_dialogs_capped_and_non_list_empty():
	raw = [{"title": f"t{i}"} for i in range(ec.MAX_DIALOGS + 2)]
	assert len(ec.sanitize_dialogs(raw)) == ec.MAX_DIALOGS
	assert ec.sanitize_dialogs("x") == [] and ec.sanitize_dialogs([{}, 3, None]) == []


def test_dialog_fields_capped_masked_and_nested_values_dropped():
	fields = [{"fieldname": f"f{i}", "value": i} for i in range(ec.MAX_DIALOG_FIELDS + 10)]
	fields[0] = {"fieldname": "api_key", "value": "sekret"}
	fields[1] = {"fieldname": "x", "value": {"nested": 1}, "label": "kept"}
	fields[2] = {"label": "Client Token", "value": "t"}
	out = ec.sanitize_dialogs([{"title": "T", "fields": fields, "buttons": ["ok"] * 20 + [3, ""]}])[0]
	assert len(out["fields"]) == ec.MAX_DIALOG_FIELDS
	assert out["fields"][0]["value"] == "***"
	assert out["fields"][1] == {"fieldname": "x", "label": "kept"}  # nested value dropped, field kept
	assert out["fields"][2]["value"] == "***"
	assert len(out["buttons"]) == ec.MAX_DIALOG_BUTTONS


def test_dialog_only_message_has_empty_lists():
	assert ec.sanitize_dialogs([{"message": "hi", "fields": "bad", "buttons": None}]) == [{"message": "hi", "fields": [], "buttons": []}]


def test_sanitize_page_keys_secrets_and_limits():
	raw = {"program": "p" * 300, "api_token": "t", "Bad": 1, "n": 3, "nan": float("nan"), "flag": True, "nested": {"a": 1}}
	out = ec.sanitize_page(raw)
	assert out == {"program": "p" * ec.MAX_PAGE_STRING, "n": 3, "flag": True}
	assert ec.sanitize_page([1]) == {}
	assert len(ec.sanitize_page({f"k{i}": i for i in range(40)})) == ec.MAX_PAGE_KEYS
