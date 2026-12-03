"""Stage registry: built-in stages plus the ``huf_knowledge_pipeline_stages`` hook.

Hook-provided stages are code (dotted paths to ``Stage`` subclasses declared in
an installed app's hooks.py), with the same trust level as vector backends.
Nothing is ever imported from DB content.
"""

from __future__ import annotations

from .base import PHASES, Stage

HOOK_NAME = "huf_knowledge_pipeline_stages"


class NoopStage(Stage):
	"""Does nothing; useful to bump the pipeline hash and in tests."""

	name = "noop"
	phase = "preprocess"
	version = "1"
	config_schema = {"label": {"type": "string", "default": ""}}

	def apply(self, doc, ctx, config):
		return None


from .stages.dedupe_chunks import DedupeChunksStage  # noqa: E402
from .stages.enrich_questions import EnrichQuestionsStage  # noqa: E402
from .stages.doc_type import DocTypeStage  # noqa: E402
from .stages.extract_ocr import ExtractOcrStage  # noqa: E402
from .stages.extract_vision import ExtractVisionStage  # noqa: E402
from .stages.image_index import ImageIndexStage  # noqa: E402
from .stages.language_detect import LanguageDetectStage  # noqa: E402
from .stages.normalize_whitespace import NormalizeWhitespaceStage  # noqa: E402
from .stages.pii_mask import PiiMaskStage  # noqa: E402
from .stages.strip_headers_footers import StripHeadersFootersStage  # noqa: E402
from .stages.table_to_markdown import TableToMarkdownStage  # noqa: E402

_BUILTINS: dict[str, type[Stage]] = {
	NoopStage.name: NoopStage,
	ExtractOcrStage.name: ExtractOcrStage,
	ExtractVisionStage.name: ExtractVisionStage,
	**{
		c.name: c
		for c in (
			StripHeadersFootersStage,
			NormalizeWhitespaceStage,
			PiiMaskStage,
			LanguageDetectStage,
			DocTypeStage,
			DedupeChunksStage,
			EnrichQuestionsStage,
			TableToMarkdownStage,
			ImageIndexStage,
		)
	},
}


def _hook_paths() -> list[str]:
	try:
		import frappe

		return list(frappe.get_hooks(HOOK_NAME) or [])
	except Exception:
		return []


def get_registry() -> dict[str, type[Stage]]:
	"""Return ``{name: Stage subclass}``. Built-ins win; first hook wins on clash."""
	registry = dict(_BUILTINS)
	for path in _hook_paths():
		try:
			import importlib

			from frappe.utils import cstr

			module_path, _, cls_name = cstr(path).rpartition(".")
			cls = getattr(importlib.import_module(module_path), cls_name)
			if not (isinstance(cls, type) and issubclass(cls, Stage)):
				raise TypeError(f"{path} is not a Stage subclass")
			if not cls.name or cls.phase not in PHASES:
				raise ValueError(f"{path} must declare name and a valid phase")
		except Exception:
			_log_error(f"Knowledge pipeline stage hook failed to load: {path}")
			continue
		if cls.name in registry:
			continue
		registry[cls.name] = cls
	return registry


def get_stage_class(name: str) -> type[Stage] | None:
	return get_registry().get(name)


def _log_error(title: str) -> None:
	try:
		import frappe

		frappe.log_error(title=title, message=frappe.get_traceback())
	except Exception:
		pass
