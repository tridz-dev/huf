#!/usr/bin/env python3
"""
Guard the skills/ bundle that Huf ships and Frappe serves as skill://huf/<name>/...

Applies the rules of Frappe's app-skill loader (frappe/mcp/skill_files.py, v16.64.0)
to every SKILL.md under skills/ (Frappe serves any depth, so skills/<group>/<name>/SKILL.md
counts too, as long as it has a parent directory below skills/): frontmatter shape, name equal
to the SKILL.md's own parent directory, UTF-8 frontmatter, 512 files and 16 MiB per skill. On top of that it rejects
symlinks, hidden files, non-regular files and bytecode caches, because the
bundle must be a plain copy that Frappe can read without skipping anything.

Usage:
    python3 scripts/check_app_skills.py            # checks <repo>/skills
    python3 scripts/check_app_skills.py <dir>      # checks another skills root
"""

import json
import os
import re
import stat
import sys
from pathlib import Path

import yaml

MAX_FILES = 512
MAX_BYTES = 16 * 1024 * 1024
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ROOT = Path(__file__).resolve().parents[1]


class SkillError(ValueError):
	"""A rule of Frappe's app-skill loader that the bundle breaks."""


def validate_frontmatter(metadata, directory_name):
	"""Same rules as frappe.mcp.skill_files.validate_frontmatter."""
	if not isinstance(metadata, dict) or not all(isinstance(key, str) for key in metadata):
		raise SkillError("frontmatter must be an object with string keys")  # noqa: TRY003
	name = metadata.get("name")
	if not isinstance(name, str) or len(name) > 64 or not SKILL_NAME.fullmatch(name):
		raise SkillError("invalid skill name")  # noqa: TRY003
	if name != directory_name:
		raise SkillError("skill name must match its directory")  # noqa: TRY003
	for field, maximum in (("description", 1024), ("compatibility", 500)):
		if field == "description" or field in metadata:
			value = metadata.get(field)
			if not isinstance(value, str) or not value.strip() or len(value) > maximum:
				raise SkillError(f"{field} must contain 1 to {maximum} characters")  # noqa: TRY003
	for field in ("license", "allowed-tools"):
		if field in metadata and not isinstance(metadata[field], str):
			raise SkillError(f"{field} must be a string")  # noqa: TRY003
	if "metadata" in metadata:
		values = metadata["metadata"]
		if not isinstance(values, dict) or not all(
			isinstance(key, str) and isinstance(value, str) for key, value in values.items()
		):
			raise SkillError("metadata must map strings to strings")  # noqa: TRY003


def check_frontmatter(text: str, directory_name: str) -> None:
	match = FRONTMATTER.match(text)
	if match is None:
		raise SkillError("SKILL.md requires YAML frontmatter")  # noqa: TRY003
	metadata = yaml.safe_load(match.group(1))
	validate_frontmatter(metadata, directory_name)
	if json.loads(json.dumps(metadata, allow_nan=False)) != metadata:
		raise SkillError("frontmatter must contain JSON-compatible values")  # noqa: TRY003


def check_entries(skills: Path, errors: list[str]) -> None:
	"""Reject symlinks, hidden entries, non-regular files and bytecode under skills/."""
	for directory, dirnames, filenames in os.walk(skills, followlinks=False):
		for name in dirnames + filenames:
			path = Path(directory, name)
			rel = path.relative_to(skills).as_posix()
			mode = path.lstat().st_mode
			if name.startswith("."):
				errors.append(f"{rel}: hidden files are not allowed in the skills bundle")
			if stat.S_ISLNK(mode):
				errors.append(f"{rel}: symlinks are not allowed")
			elif name == "__pycache__" or name.endswith(".pyc"):
				errors.append(f"{rel}: bytecode caches are not allowed")
			elif name not in dirnames and not stat.S_ISREG(mode):
				errors.append(f"{rel}: only regular files are allowed")


def check_skill(skills: Path, skill_md: Path, errors: list[str]) -> int:
	"""Validate one SKILL.md and its directory. Returns the number of files it carries."""
	skill_dir = skill_md.parent
	rel = skill_md.relative_to(skills).as_posix()
	if skill_dir == skills:
		errors.append(f"{rel}: SKILL.md must sit inside a skill directory, skills/<name>/SKILL.md")
		return 0
	try:
		check_frontmatter(skill_md.read_bytes().decode("utf-8"), skill_dir.name)
	except (ValueError, TypeError, yaml.YAMLError) as error:
		errors.append(f"{rel}: {error}")
	files = [Path(d, f) for d, _, names in os.walk(skill_dir) for f in names]
	total = 0
	for path in files:
		size = path.lstat().st_size  # lstat: a dangling symlink is reported by check_entries, not a crash
		total += size
		if size > MAX_BYTES:
			errors.append(f"{path.relative_to(skills).as_posix()}: exceeds the 16 MiB file limit")
	if len(files) > MAX_FILES:
		errors.append(f"{rel}: skill has {len(files)} files, the limit is {MAX_FILES}")
	if total > MAX_BYTES:
		errors.append(f"{rel}: skill totals {total} bytes, the limit is 16 MiB")
	return len(files)


def main(argv: list[str]) -> int:
	skills = Path(argv[1]) if len(argv) > 1 else ROOT / "skills"
	if not skills.is_dir():
		print(f"no skills directory at {skills}")
		return 1
	errors: list[str] = []
	check_entries(skills, errors)
	skill_files = sorted(p for p in skills.rglob("SKILL.md") if not p.is_symlink())
	if not skill_files:
		errors.append("no SKILL.md found under the skills directory")
	count = 0
	for skill_md in skill_files:
		count += check_skill(skills, skill_md, errors)
	if errors:
		print("skills bundle check failed:")
		for error in errors:
			print(f"  {error}")
		return 1
	print(f"skills bundle ok: {len(skill_files)} skill(s), {count} file(s)")
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv))
