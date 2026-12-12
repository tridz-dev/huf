"""Skill applier (`kind: Skill`)."""

from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec

STR, BOOL = FieldSpec("str"), FieldSpec("bool")


class SkillApplier(Applier):
	kind = "Skill"
	doctype = "Skill"
	name_field = "skill_name"
	scalars = {
		"title": STR,
		"description": STR,
		"instructions": STR,
		"status": FieldSpec("str", ("Draft", "Active", "Disabled")),
		"auto_load": BOOL,
		"version": STR,
		"author": STR,
		"skill_category": STR,
	}
	create_defaults = {"source_type": "Local", "status": "Draft"}

	def create(self, manifest):
		if "title" not in manifest.spec:
			manifest = type(manifest)(
				manifest.kind, manifest.name, {**manifest.spec, "title": manifest.name}, manifest.index
			)
		return super().create(manifest)
