"""Example specs for page authors: complete, small, valid, and free of the subject the benchmark uses."""

# ruff: noqa: S101

import importlib.util
import json
import re
import sys
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

FOLDER = Path(__file__).parents[1] / "builder_authoring" / "examples"
MAX_BYTES = 1800
ARCHETYPES = {"landing", "listing", "detail", "about", "pricing", "contact", "article", "simple"}
RESERVED = re.compile(r"\b(books?|booking|librar\w*|borrow\w*|loans?|lending|member(ship)?s?)\b", re.I)
HYPE = re.compile(
	r"\b(seamless\w*|unlock\w*|elevate\w*|empower\w*|world-class|cutting-edge|leverage|effortless\w*|revolution\w*|lorem)\b", re.I
)
FIELDS = {
	"Course": {
		"course_name": "Data", "start_date": "Date", "campus": "Data", "short_description": "Small Text", "status": "Select",
		"slug": "Data",
	},
	"Rental Home": {
		"title": "Data", "neighbourhood": "Data", "monthly_rent": "Currency", "summary": "Small Text", "cover_photo": "Attach Image",
		"description": "Text Editor", "bedrooms": "Int", "floor_area": "Data", "available_from": "Date", "deposit": "Currency",
		"status": "Select", "slug": "Data",
	},
}  # fmt: skip


def _load():
	"""The examples package on its own, so these tests do not need the rest of the engine."""
	spec = importlib.util.spec_from_file_location("builder_examples_under_test", FOLDER / "__init__.py")
	module = importlib.util.module_from_spec(spec)
	sys.modules[spec.name] = module
	spec.loader.exec_module(module)
	return module


examples = _load()
NAMES = examples.names()


def _specs():
	return [examples.get(name)["spec"] for name in NAMES]


def _kinds(spec):
	return [section["kind"] for section in spec.get("sections") or []]


def test_every_archetype_has_an_example_and_landing_has_three():
	assert len(NAMES) == 10
	assert {spec["archetype"] for spec in _specs()} == ARCHETYPES
	assert set(NAMES) >= ARCHETYPES
	assert sum(spec["archetype"] == "landing" for spec in _specs()) == 3
	assert all(examples.get(name)["spec"]["archetype"] == name for name in ARCHETYPES)


def test_loader_returns_fresh_copies_and_none_for_unknown_names():
	examples.get("landing")["spec"].clear()
	assert examples.get("landing")["spec"]
	assert examples.get("../landing") is None
	assert examples.get("nope") is None
	assert examples.index().keys() == set(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_example_is_small_and_clean(name):
	example = examples.get(name)
	assert set(example) == {"name", "when", "spec"}
	assert "\n" not in example["when"] and 30 < len(example["when"]) <= 180
	text = json.dumps(example["spec"], ensure_ascii=False, separators=(",", ":"))
	assert len(text.encode()) <= MAX_BYTES
	assert not RESERVED.search(json.dumps(example, ensure_ascii=False))
	assert not HYPE.search(text)
	assert "\u2014" not in text and "!" not in text


def test_examples_do_not_invent_proof():
	for spec in _specs():
		shown = set(_kinds(spec)) | set(spec.get("content") or {})
		assert not shown & {"stats", "quotes"}


def test_examples_teach_variety():
	specs = _specs()
	# design is optional in a spec: examples without one take the site's design, so the look checks use the ones that set it
	designed = [spec["design"] for spec in specs if "design" in spec]
	looks = [json.dumps(design, sort_keys=True) for design in designed]
	assert len(set(looks)) == len(looks)
	assert {design["type"] for design in designed} == {"editorial", "grotesk", "humanist", "technical"}
	assert any(isinstance(design["palette"], dict) for design in designed)
	assert any("content" in spec for spec in specs) and any("sections" in spec for spec in specs)
	outlines = [tuple(_kinds(spec)) or tuple(spec["content"]) for spec in specs]
	assert len(set(outlines)) == len(outlines)


@pytest.fixture
def engine(monkeypatch):
	"""The validator with the site it would read replaced by a small fake."""
	pytest.importorskip("huf.ai.deskai.builder_authoring.sections")
	pytest.importorskip("huf.ai.deskai.builder_authoring.design")
	validator = pytest.importorskip("huf.ai.deskai.builder_authoring.validator")
	from huf.ai.deskai.builder_authoring import archetypes
	from huf.ai.deskai.builder_authoring.data import fields
	from huf.ai.deskai.builder_authoring.store import provenance

	def meta(doctype):
		return SimpleNamespace(
			fields=[{"fieldname": n, "label": n.replace("_", " ").capitalize(), "fieldtype": t} for n, t in FIELDS[doctype].items()]
		)

	monkeypatch.setattr(fields, "frappe", SimpleNamespace(get_meta=meta))
	monkeypatch.setattr(
		fields, "doctype_refusal", lambda name: None if name in FIELDS else ("unknown_doctype", f"{name} is missing")
	)
	monkeypatch.setattr(fields, "sees_every_record", lambda name: True)
	monkeypatch.setattr(provenance, "site_memory", lambda: {"design": None})
	monkeypatch.setattr(validator, "check_free", lambda *args, **kwargs: None)
	forms = [{"name": "Appointment Request", "route": "appointment-request"}]
	monkeypatch.setattr(validator, "frappe", SimpleNamespace(get_list=lambda *args, **kwargs: forms))
	monkeypatch.setattr(archetypes, "frappe", SimpleNamespace(db=SimpleNamespace(get_value=lambda *args, **kwargs: None)))
	return validator


@pytest.mark.parametrize("name", NAMES)
def test_example_passes_the_validator(engine, name):
	plan, errors = engine.check_spec(examples.get(name)["spec"])
	assert errors == []
	kinds = [section["kind"] for section in plan["sections"]]
	assert kinds[0] == "nav" and kinds[-1] == "footer"
	anchors = {f"#{section['id']}" for section in plan["sections"]}
	links = set(re.findall(r'"href": "(#[^"]+)"', json.dumps(plan["sections"])))
	assert links <= anchors
	pairs = [(section["kind"], section.get("variant")) for section in plan["sections"]]
	assert all(a != b for a, b in pairwise(pairs))
