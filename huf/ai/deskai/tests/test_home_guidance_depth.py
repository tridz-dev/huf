"""Native home guidance teaches subtitle, counts and lists depth."""

# ruff: noqa: S101

from huf.ai.deskai.tools import speed

ORIGINAL_LENGTH = 721


def test_guidance_mentions_depth():
	text = speed.NATIVE_HOME_GUIDANCE
	assert "home.subtitle" in text
	assert "3-4 counts" in text
	assert "2 lists" in text
	assert "setup" in text


def test_guidance_stays_short():
	assert len(speed.NATIVE_HOME_GUIDANCE) <= ORIGINAL_LENGTH + 600
