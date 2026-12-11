"""Focused contract and boundary tests for the internal Studio draft adapter."""

# ruff: noqa: S101

from unittest.mock import Mock, patch

import pytest

from huf.ai.deskai.restore import studio_draft
from huf.ai.deskai.contracts import ContractError


def payload(**overrides):
	data = {
		"version": 1,
		"app_name": "internal_tools",
		"page_name": "dashboard",
		"section_id": "container-a1b2",
		"text_block_id": "TextBlock-c3d4",
		"text": "Daily overview",
		"known_modified": "2026-12-01 12:00:00",
	}
	data.update(overrides)
	return data


def native_blocks():
	return [
		{
			"componentId": "root",
			"componentName": "div",
			"blockName": "body",
			"originalElement": "body",
			"children": [
				{
					"componentId": "container-a1b2",
					"componentName": "container",
					"blockName": "container",
					"originalElement": "div",
					"children": [
						{
							"componentId": "TextBlock-c3d4",
							"componentName": "TextBlock",
							"componentProps": {
								"text": "Current overview",
								"tag": "h2",
								"fontSize": "text-xl",
							},
						}
					],
				}
			],
		}
	]


def target():
	page = Mock()
	page.name = "dashboard"
	page.studio_app = "internal_tools"
	page.is_standard = 0
	page.modified = "2026-12-01 12:00:00"
	page.draft_blocks = None
	page.blocks = __import__("json").dumps(native_blocks())
	page.published = 1
	page.save_draft.return_value = "2026-12-01 12:05:00"
	app = Mock()
	app.name = "internal_tools"
	app.is_standard = 0
	return page, app


def test_edit_changes_native_textblock_under_html_container_and_saves_draft():
	page, app = target()
	with (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft, "studio_draft_supported", return_value=True),
	):
		result = studio_draft.update_section_text(payload())

	assert result["draft_only"] is True
	assert result["published"] is True
	app.check_permission.assert_any_call("read")
	app.check_permission.assert_any_call("write")
	page.check_permission.assert_any_call("read")
	page.check_permission.assert_any_call("write")
	page.reject_if_stale.assert_called_once_with("2026-12-01 12:00:00")
	args, kwargs = page.save_draft.call_args
	assert '"text":"Daily overview"' in args[0]
	assert '"tag":"h2"' in args[0]
	assert kwargs == {"known_modified": "2026-12-01 12:00:00"}
	page.publish.assert_not_called()


@pytest.mark.parametrize(
	"changes, message",
	[
		({"version": 2}, "unsupported contract version"),
		({"raw_html": "<b>hello</b>"}, "unrecognized fields"),
		({"fields": {"title": "hello"}}, "unrecognized fields"),
		({"text": "<script>alert(1)</script>"}, "plain text"),
		({"text": "<h2>Heading</h2>"}, "plain text"),
		({"text": "{{ route }}"}, "plain text"),
		({"known_modified": ""}, "known_modified"),
	],
)
def test_edit_rejects_untyped_active_or_dynamic_content(changes, message):
	with pytest.raises(ContractError, match=message):
		studio_draft._validate_edit(payload(**changes))


def test_edit_rejects_missing_or_ambiguous_section_without_save():
	page, app = target()
	blocks = native_blocks()
	blocks[0]["children"].append(blocks[0]["children"][0].copy())
	page.blocks = __import__("json").dumps(blocks)
	with (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft, "studio_draft_supported", return_value=True),
	):
		with pytest.raises(ContractError, match="exactly one"):
			studio_draft.update_section_text(payload())
	page.save_draft.assert_not_called()


def test_edit_rejects_non_html_container():
	page, app = target()
	blocks = native_blocks()
	blocks[0]["children"][0]["componentName"] = "TextBlock"
	page.blocks = __import__("json").dumps(blocks)
	with (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft, "studio_draft_supported", return_value=True),
	):
		with pytest.raises(ContractError, match="HTML container"):
			studio_draft.update_section_text(payload())
	page.save_draft.assert_not_called()


def test_edit_rejects_non_literal_or_dynamic_existing_text():
	page, app = target()
	blocks = native_blocks()
	text = blocks[0]["children"][0]["children"][0]["componentProps"]
	text["text"] = "{{ context.route }}"
	page.blocks = __import__("json").dumps(blocks)
	with (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft, "studio_draft_supported", return_value=True),
	):
		with pytest.raises(ContractError, match="dynamic or active content"):
			studio_draft.update_section_text(payload())
	page.save_draft.assert_not_called()


def test_preview_reads_native_draft_tree_after_page_and_app_read_permissions():
	page, app = target()
	page.draft_blocks = __import__("json").dumps(native_blocks())
	with (
		patch.object(studio_draft, "_load_target", return_value=(page, app)),
		patch.object(studio_draft.frappe, "get_attr", return_value=lambda: None),
	):
		result = studio_draft.read_page_preview(app_name="internal_tools", page_name="dashboard")
	assert result["blocks"][0]["children"][0]["componentId"] == "container-a1b2"
	app.check_permission.assert_called_once_with("read")
	page.check_permission.assert_called_once_with("read")
