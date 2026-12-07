# ruff: noqa: S101

import pytest

from huf.ai.deskai import action_registry
from huf.ai.deskai.contracts import ContractError


@pytest.fixture
def clean_registry(monkeypatch):
	monkeypatch.setattr(action_registry, "_REGISTRY", dict(action_registry._REGISTRY))


def test_existing_studio_kinds_are_registered():
	for kind in ("studio_draft_text", "studio_publish_page", "studio_restore_page"):
		spec = action_registry.get(kind)
		assert spec.kind == kind
		assert spec.policy_capability == kind
		assert spec.requires_confirmation is True


def test_unknown_kind_is_rejected():
	for kind in ("nope", "", None):
		with pytest.raises(ContractError, match="unknown action kind"):
			action_registry.get(kind)


def test_register_and_get(clean_registry):
	def handler():
		return None

	spec = action_registry.register("report_create", handler, "report_create", False)
	assert action_registry.get("report_create") is spec
	assert spec.handler is handler
	assert "report_create" in action_registry.kinds()


def test_duplicate_registration_is_rejected(clean_registry):
	with pytest.raises(ContractError, match="already registered"):
		action_registry.register("studio_draft_text", None, "studio_draft_text", True)


@pytest.mark.parametrize(
	"args",
	[
		("", None, "cap", True),
		("k", None, " ", True),
		("k", 5, "cap", True),
		("k", None, "cap", "yes"),
	],
)
def test_malformed_registration_is_rejected(clean_registry, args):
	with pytest.raises(ContractError):
		action_registry.register(*args)
	assert "k" not in action_registry.kinds()
