# ruff: noqa: S101
"""The guide is generated from the live registries, stays one screen long and its examples really compile."""

import json

import pytest

from huf.ai.external.pages.tests.fake_site import FIELDS

CATALOG = {
	"archetypes": {
		"content": "brand, links; plus any section kind with its slots.",
		"list": {
			"landing": {"about": "One offer.", "always": ["nav", "hero", "footer"], "when_given": ["cta"], "needs_one_of": ["steps", "faq"]},
			"listing": {"about": "Public records.", "always": ["nav", "collection", "footer"]},
		},
	},
	"sections": {
		"hero": {
			"variants": ["type_led", "split"],
			"slots": {
				"heading": "required. the offer in plain words, up to 110 characters",
				"actions": "list of 1-2: {label: text, up to 40 characters; href: link: /path, #section-id, https://}",
				"image": "{src: /files/... or https://; alt: what the picture shows}",
				"points": "list of 2-4: {title: text; body?: text; links?: list of 1-6: {label: text; href: link}}",
				"ratio": "wide | square (crop)",
			},
		}
	},
	"design": {"palette": {"ink": "Black on white", "clay": "Warm"}, "type": ["grotesk"]},
}


@pytest.fixture
def builder(client, monkeypatch):
	monkeypatch.setattr(client.builder, "catalog", lambda: CATALOG)
	return client


def test_studio_overview_is_one_screen_with_everything_a_spec_needs(client):
	text = client.call("guide", surface="studio")
	assert len(text) < 3800
	from importlib import import_module

	archetypes = import_module("huf.ai.deskai.studio_authoring.archetypes")
	for word in (*archetypes.ARCHETYPES, *archetypes.REQUIRED, *(archetypes.OPTIONAL - {"app_title"}), "huf_page_create"):
		assert word in text, word
	assert set(client.guide.STUDIO_NEEDS) >= set(archetypes.ARCHETYPES)


def test_studio_example_validates_as_it_stands(client):
	spec = json.loads(client.call("guide", surface="studio").split("## Example\n")[1].split("\n\nTopics")[0])
	result = client.call("validate", surface="studio", spec=spec)
	assert result["ok"], result
	assert result["findings"] == [], result["findings"]


@pytest.mark.parametrize("archetype", ["work_queue", "browse_detail", "overview", "board", "schedule", "entry"])
def test_stated_needs_are_what_the_compiler_needs(client, archetype):
	given = {"overview": {"group_by": "status"}, "board": {"group_by": "status"}, "schedule": {"date_field": "due_date"}}
	page = {
		"app": "new:Desk", "archetype": archetype, "title": "T", "doctype": "Service Request",
		"fields": [name for name, *_ in FIELDS["Service Request"]], **given.get(archetype, {}),
	}  # fmt: skip
	assert client.call("validate", surface="studio", spec=page)["ok"]


def test_every_topic_answers_and_an_unknown_one_lists_them(builder):
	for surface, topics in builder.guide.TOPICS.items():
		for topic in topics:
			assert len(builder.call("guide", surface=surface, topic=topic)) > 40, (surface, topic)
	assert builder.call("guide", surface="studio", topic="data_table").startswith("data_table: needs binding, columns")
	error = builder.refused("guide", surface="builder", topic="heros")
	assert error["errors"][0]["fix"] == "Use 'hero'." and "patch" in error["errors"][0]["allowed"]


def test_builder_overview_comes_from_the_catalog(builder):
	text = builder.call("guide", surface="builder")
	assert (
		"- hero (type_led|split): heading*, actions[1-2]:link, image, "
		"points[2-4]{title, body?, links?[1-6]:link}, ratio=wide|square"
	) in text
	assert "- landing: hero + one of steps, faq\n- listing: collection" in text
	card = builder.call("guide", surface="builder", topic="landing")
	assert "One offer. Has nav, hero, footer. Needs one of steps, faq" in card
	assert "Adds when content has it: cta" in card and "content: brand, links" in card
	assert "palette ink|clay" in text
	assert "public_filter" in text and "public_filter" in builder.call("guide", surface="builder", topic="data")
	assert "up to 110 characters" in builder.call("guide", surface="builder", topic="hero")


def test_skill_carries_the_same_text_and_names_only_real_tools(builder):
	import re

	manifest = builder.skill.get_page_authoring_skill_manifest()
	text = manifest["instructions"]
	assert manifest["name"] == "huf_page_authoring"
	assert builder.skill.sections()["flow"] in text and builder.guide.studio_archetypes() in text
	assert builder.guide.builder_sections(CATALOG) in text
	assert "deskai" not in text
	assert set(re.findall(r"huf_page_\w+", text)) <= set(builder.tools.TOOLS)


def test_skill_syncs_on_a_site_without_builder(client, monkeypatch):
	def missing():
		raise ImportError

	monkeypatch.setattr(client.builder, "catalog", missing)
	assert "## Studio blocks" in client.skill.get_page_authoring_skill_manifest()["instructions"]


def test_tool_list_stays_small(client):
	assert len(json.dumps(client.tools.list_tools())) < 7500


def test_builder_cards_match_the_real_engine(client):
	"""The hand-written Builder text against ``builder_authoring``: ops, topics, example and length."""
	import re
	from importlib import import_module

	try:
		service = import_module("huf.ai.deskai.builder_authoring.service")
	except ImportError:
		pytest.skip("builder_authoring is not in this checkout")
	catalog = service.catalog()
	card = client.guide.render("builder", "patch")
	assert set(re.findall(r'\{op:"(\w+)"', card)) == set(catalog["patch_ops"])
	text = client.guide.overview("builder")
	assert len(text) < 5500
	for word in (*catalog["archetypes"]["list"], *catalog["sections"], *(k for k in catalog["spec"] if k != "sections")):
		assert word in text, word
	spec = json.loads(text.split("## Example\n")[1].split("\n\nTopics")[0])
	assert spec == client.builder.example("listing")["spec"]


def test_every_example_is_a_topic_and_nothing_mentions_a_library(client):
	import re

	names = client.builder.example_names()
	assert "listing" in names
	everything = client.guide.reference() + "".join(client.skill.sections().values())
	for name in names:
		card = client.call("guide", surface="builder", topic=f"example:{name}")
		assert json.loads(card.splitlines()[-1]) == client.builder.example(name)["spec"]
		everything += card
	for surface, topics in client.guide.TOPICS.items():
		everything += "".join(client.guide.render(surface, topic) for topic in ("", *topics))
	assert not re.findall(r"(?i)\b(?:librar\w*|books?|loans?|borrow\w*)\b", everything)
	assert client.refused("guide", surface="builder", topic="example:nope")["code"] == "unknown_topic"


def test_one_guide_call_returns_the_screen_and_the_fields(client):
	text = client.call("guide", surface="studio", doctypes=["Service Request", "User", "Service Requests"])
	assert "## Example" in text
	site = json.loads(text.split("## This site\n")[1])
	good, denied, unknown = site["doctypes"]
	assert good["fields"]["status"].startswith("Select [Open") and "apps" in site
	assert denied["error"]["code"] == "sensitive_doctype" or denied["error"]["code"] == "unknown_doctype"
	assert unknown["error"]["allowed"] == ["Service Request"] and unknown["error"]["fix"]


def test_several_topics_in_one_call(builder):
	text = builder.call("guide", surface="builder", topics=["hero", "patch", "heros", "overview"])
	assert "up to 110 characters" in text and 'op:"set_text"' in text and "# Pages with Huf" in text
	assert "Use 'hero'." in text
	assert "# Pages with Huf" not in builder.call("guide", surface="builder", topics=["hero", "patch"])
	assert builder.refused("guide", surface="builder", topics=["zzz", "yyy"])["code"] == "unknown_topic"


def test_new_compiler_parameters_appear_without_an_edit(client, monkeypatch):
	from importlib import import_module

	archetypes = import_module("huf.ai.deskai.studio_authoring.archetypes")
	monkeypatch.setattr(archetypes, "OPTIONAL", {*archetypes.OPTIONAL, "opens", "brand_new"})
	monkeypatch.setattr(archetypes, "ARCHETYPES", (*archetypes.ARCHETYPES, "gallery"))
	text = client.call("guide", surface="studio")
	assert "`brand_new`" in text and "- gallery" in text


def test_rare_sections_are_named_and_never_required(client):
	text = client.guide.overview("builder")
	catalog = client.builder.catalog()
	for kind in client.guide.RARE:
		assert f"- {kind} (" not in text and kind in text
	for info in catalog["archetypes"]["list"].values():
		needed = set(info["always"]) & set(client.guide.RARE)
		for kind in needed:
			assert not [s for s in catalog["sections"][kind]["slots"].values() if s.startswith("required")], kind
	for word in ("count_label", "suffix", "values", "`columns`", "`status:true`"):
		assert word in text
	assert "data_waits_for_publish" in client.guide.render("builder", "patch")
