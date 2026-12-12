# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Frontmatter and file-tree validation for skill import (split out of importer)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from frappe import _

NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_SKILL_FILES = 512
MAX_SKILL_BYTES = 16 * 1024 * 1024


def _error(message: str) -> Exception:
	from huf.ai.skills.importer import SkillImportError

	return SkillImportError(message)


def validate_frontmatter(
	data: dict[str, Any], folder_name: str | None = None
) -> tuple[dict[str, Any], list[str]]:
	"""Validate parsed SKILL.md frontmatter; return (data, warnings).

	Underscores in ``name`` are normalized to hyphens with a warning so skills
	written before the name rules existed keep importing. A name that differs
	from the folder name only warns.
	"""
	warnings: list[str] = []

	try:
		json.dumps(data)
	except (TypeError, ValueError) as e:
		raise _error(_("SKILL.md frontmatter must be JSON-serializable: {0}").format(str(e))) from e

	name = data.get("name")
	if not isinstance(name, str) or not name:
		raise _error(_("SKILL.md frontmatter requires a 'name' string."))
	if "_" in name:
		fixed = name.replace("_", "-")
		warnings.append(_("Skill name '{0}' contains underscores; imported as '{1}'.").format(name, fixed))
		name = fixed
	if len(name) > MAX_NAME_LENGTH:
		raise _error(_("Skill name must be at most {0} characters.").format(MAX_NAME_LENGTH))
	if not NAME_PATTERN.fullmatch(name):
		raise _error(
			_("Skill name '{0}' is invalid: use lowercase letters, digits and single hyphens.").format(name)
		)
	data["name"] = name

	if folder_name and folder_name.replace("_", "-") != name:
		warnings.append(_("Skill name '{0}' does not match its folder name '{1}'.").format(name, folder_name))

	description = data.get("description")
	if not isinstance(description, str) or not description.strip():
		raise _error(_("SKILL.md frontmatter requires a non-empty 'description'."))
	if len(description) > MAX_DESCRIPTION_LENGTH:
		raise _error(_("Skill description must be at most {0} characters.").format(MAX_DESCRIPTION_LENGTH))

	metadata = data.get("metadata")
	if metadata is not None:
		if not isinstance(metadata, dict) or not all(
			isinstance(k, str) and isinstance(v, str) for k, v in metadata.items()
		):
			raise _error(_("SKILL.md 'metadata' must be a mapping of string keys to string values."))

	return data, warnings


def scan_skill_tree(root: str | Path) -> list[Path]:
	"""Return the importable files under ``root``.

	Hidden files and directories and symlinks are skipped. Raises when the skill
	holds more than ``MAX_SKILL_FILES`` files or ``MAX_SKILL_BYTES`` bytes.
	"""
	root = Path(root)
	if (root / "SKILL.md").is_symlink():
		raise _error(_("SKILL.md must not be a symbolic link."))

	files: list[Path] = []
	total = 0
	for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
		dirnames[:] = [
			d for d in dirnames if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d))
		]
		for filename in filenames:
			path = Path(dirpath, filename)
			if filename.startswith(".") or path.is_symlink():
				continue
			files.append(path)
			total += path.stat().st_size
			if len(files) > MAX_SKILL_FILES:
				raise _error(_("The skill has more than {0} files.").format(MAX_SKILL_FILES))
			if total > MAX_SKILL_BYTES:
				raise _error(
					_("The skill is larger than {0} MiB.").format(MAX_SKILL_BYTES // (1024 * 1024))
				)
	return files
