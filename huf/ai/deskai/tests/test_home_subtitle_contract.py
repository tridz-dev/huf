"""Blueprint `home.subtitle` contract."""

# ruff: noqa: S101

import pytest

from huf.ai.deskai import contracts
from huf.ai.deskai.app_builder import schema, validation

SUBTITLE = "Issue and return books, and see what is due."


def _spec(home):
	return {
		"title": "Library Desk",
		"role": "Staff",
		"doctypes": [{"name": "Book", "fields": [{"label": "Title", "fieldname": "title", "fieldtype": "Data"}]}],
		"reports": [],
		"home": home,
	}


@pytest.fixture(autouse=True)
def _boundary(monkeypatch):
	from types import SimpleNamespace

	import frappe

	db = SimpleNamespace(exists=lambda doctype, name=None: (doctype, name) == ("Role", "Staff"), get_value=lambda doctype, name, field: (None,) if isinstance(field, list) else int(field == "desk_access"))
	monkeypatch.setattr(frappe, "db", db, raising=False)


def _home(**extra):
	return {"landing": False, **extra}


def test_valid_subtitle_is_kept_and_stripped():
	out = validation.validate_blueprint(_spec(_home(subtitle=f"  {SUBTITLE} ")))
	assert out["home"]["subtitle"] == SUBTITLE


def test_subtitle_over_limit_rejected():
	assert len(validation.validate_blueprint(_spec(_home(subtitle="a" * 140)))["home"]["subtitle"]) == 140
	with pytest.raises((contracts.ContractError, contracts.SchemaError)):
		validation.validate_blueprint(_spec(_home(subtitle="a" * 141)))


@pytest.mark.parametrize("bad", ["<b>Hi</b>", "a > b"])
def test_subtitle_markup_rejected(bad):
	with pytest.raises((contracts.ContractError, contracts.SchemaError)):
		validation.validate_blueprint(_spec(_home(subtitle=bad)))


@pytest.mark.parametrize("empty", ["", "   "])
def test_empty_or_absent_subtitle_omitted(empty):
	assert "subtitle" not in validation.validate_blueprint(_spec(_home(subtitle=empty)))["home"]
	assert "subtitle" not in validation.validate_blueprint(_spec(_home()))["home"]


def test_schema_lists_subtitle_optional():
	home = schema.blueprint_schema()["properties"]["home"]
	assert home["properties"]["subtitle"]["type"] == "string"
	assert home["properties"]["subtitle"]["maxLength"] == 140
	assert "subtitle" not in home.get("required", [])
