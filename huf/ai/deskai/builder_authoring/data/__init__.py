"""Typed record source of a public page: checked against the caller's permissions, then turned into a data script."""

from huf.ai.deskai.builder_authoring.data.fields import readable_doctypes, safe_fields
from huf.ai.deskai.builder_authoring.data.script import check_script, page_script
from huf.ai.deskai.builder_authoring.data.source import (
	bound_exposure,
	exposure,
	merge_exposures,
	normalize_source,
	source_findings,
)

__all__ = [
	"bound_exposure",
	"check_script",
	"exposure",
	"merge_exposures",
	"normalize_source",
	"page_script",
	"readable_doctypes",
	"safe_fields",
	"source_findings",
]
