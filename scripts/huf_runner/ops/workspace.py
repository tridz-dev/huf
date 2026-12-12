"""Workspace confinement: every path resolves inside one root or the op is refused."""

from __future__ import annotations

import os
from pathlib import Path

from .schema import OpError


class Workspace:
	def __init__(self, root: str):
		p = Path(root).expanduser()
		if not p.is_dir():
			raise ValueError(f"workspace {root!r} is not a directory")
		self.root = p.resolve()
		self.label = self.root.name

	def resolve(self, rel, *, must_exist: bool = True) -> Path:
		if not isinstance(rel, str) or not rel or "\x00" in rel:
			raise OpError("invalid_path", "path must be a non-empty string")
		if os.path.isabs(rel) or rel.startswith("~"):
			raise OpError("outside_workspace", "absolute paths are not allowed")
		if ".." in Path(rel).parts:
			raise OpError("outside_workspace", "'..' is not allowed")
		target = self.root / rel
		# resolve() follows symlinks, so a link pointing out of the root is caught here
		real = target.resolve()
		if real != self.root and self.root not in real.parents:
			raise OpError("outside_workspace", "path escapes the workspace")
		if must_exist and not real.exists():
			raise OpError("not_found", f"{rel} does not exist")
		return real

	def rel(self, p: Path) -> str:
		return str(p.relative_to(self.root)) or "."
