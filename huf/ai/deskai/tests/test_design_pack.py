from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.deskai.tools import design_pack as dp
from huf.ai.deskai.tools import speed


def _words(t):
	return len(t.split())


def test_budgets():
	assert _words(dp.PREFIX) + _words(dp.SUFFIX) <= 150  # ~800 tokens ceiling with margin
	assert _words(dp.REPAIR_GUIDE) <= 300  # ~2K tokens ceiling with margin


def test_pack_only_with_app_intent_and_tool():
	studio = SimpleNamespace(name="deskai_propose_studio_app_draft")
	with patch("huf.ai.deskai.tools.design_context.build_digest", return_value="DIGEST"):
		text = speed._tool_scoped_instructions([studio], "Build a Studio app")
		assert dp.PREFIX in text and dp.SUFFIX in text
		assert text.index(dp.PREFIX) < text.index("DIGEST") < text.index(dp.SUFFIX)
		assert speed._tool_scoped_instructions([studio], "What can I do here?") == ""
		assert speed._tool_scoped_instructions([SimpleNamespace(name="deskai_navigate")], "Build a Studio app") == ""


def test_flag_off_removes_pack():
	studio = SimpleNamespace(name="deskai_propose_studio_app_draft")
	with patch.object(dp, "enabled", return_value=False), patch(
		"huf.ai.deskai.tools.design_context.build_digest", return_value=""
	):
		text = speed._tool_scoped_instructions([studio], "Build a Studio app")
	assert dp.PREFIX not in text and dp.SUFFIX not in text
