"""Pure tests for deskai.schema_check (path-aware structural checker)."""

import pytest

from huf.ai.deskai import schema_check as sc


def _errors(value, schema, hooks=None):
	checker = sc.Checker(hooks)
	checker.check(value, schema)
	return checker.errors


def test_export_strips_x_keys_recursively_without_mutating():
	schema = {"type": "object", "x-hint": 1, "properties": {"a": {"type": "string", "x-pattern-hint": "h"}}, "list": [{"x-y": 1, "k": 2}]}
	out = sc.export(schema)
	assert out == {"type": "object", "properties": {"a": {"type": "string"}}, "list": [{"k": 2}]}
	assert "x-hint" in schema


@pytest.mark.parametrize(
	"value,expected,ok",
	[(True, "integer", False), (True, "number", False), (1, "integer", True), (1.5, "number", True),
	 (1.5, "integer", False), (True, "boolean", True), ("a", "string", True), ({}, "object", True), ([], "array", True)],
)
def test_type_ok(value, expected, ok):
	assert sc.type_ok(value, expected) is ok


def test_suggest_synonym_prefix_close_and_none():
	assert sc.suggest("type", ["kind", "title"]) == "; did you mean 'kind'?"
	assert sc.suggest("type", ["title"]) == ""  # synonym target not allowed
	assert sc.suggest("tit", ["title", "kind"]) == "; did you mean 'title'?"
	assert sc.suggest("zzzz", ["title"]) == ""


def test_wrong_type_message_and_truncated_value():
	errs = _errors("x" * 100, {"type": "integer"})
	assert len(errs) == 1 and errs[0].startswith("(root): expected integer, got string ")
	assert "..." in errs[0]


def test_object_unknown_missing_and_nested_path():
	schema = {"type": "object", "required": ["kind"], "properties": {"kind": {"type": "string"}, "n": {"type": "object", "properties": {"x": {"type": "integer"}}}}}
	errs = _errors({"type": "a", "n": {"x": "s"}}, schema)
	assert any("unknown key 'type'; did you mean 'kind'?" in e for e in errs)
	assert any("missing required key 'kind'" in e for e in errs)
	assert any(e.startswith("n.x: expected integer") for e in errs)


def test_enum_maxlength_pattern_minlength():
	assert "allowed: a, b" in _errors("c", {"type": "string", "enum": ["a", "b"]})[0]
	assert "at most 3" in _errors("abcd", {"type": "string", "maxLength": 3})[0]
	assert "must match hint" in _errors("zz", {"type": "string", "pattern": "[a-c]+", "x-pattern-hint": "hint"})[0]
	assert _errors("abc", {"type": "string", "pattern": "[a-c]+"}) == []
	assert _errors("   ", {"type": "string", "minLength": 1}) == ["(root): must not be empty"]


def test_integer_range_and_bool_rejected_as_integer():
	schema = {"type": "integer", "minimum": 1, "maximum": 3}
	assert _errors(2, schema) == []
	assert "allowed range 1 to 3" in _errors(9, schema)[0]
	assert "expected integer, got boolean" in _errors(True, schema)[0]


def test_array_size_items_and_index_paths():
	schema = {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string"}}
	assert "needs 1 to 2" in _errors([], schema)[0]
	errs = _errors(["a", 1, "c"], schema)
	assert any("has 3 item(s)" in e for e in errs)
	assert any(e.startswith("[1]: expected string") for e in errs)
	assert not any(e.startswith("[2]") for e in errs)  # items beyond max+1 are not walked


def test_x_accepts_and_x_object_and_hook():
	assert _errors("a", {"x-accepts": ["string", "integer"]}) == []
	assert "string or integer" in _errors([], {"x-accepts": ["string", "integer"]})[0]
	nested = {"type": ["object"], "x-accepts": ["object", "string"], "x-object": {"type": "object", "properties": {"a": {"type": "integer"}}}}
	assert _errors({"a": "s"}, nested)[0].startswith("a: expected integer")
	seen = []
	assert _errors("v", {"type": "integer", "x-hook": "h"}, {"h": lambda v, p, c: seen.append((v, p))}) == []
	assert seen == [("v", "")]


def test_schema_error_collects_all():
	err = sc.SchemaError(["a", "b"])
	assert err.errors == ["a", "b"] and "2 problem(s)" in str(err)
