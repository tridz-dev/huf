# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Huf Admin must hold every DocType right that Huf Manager holds."""

import json
import unittest
from pathlib import Path

DOCTYPE_ROOT = Path(__file__).resolve().parents[2] / "huf" / "doctype"
RIGHTS = (
	"read", "write", "create", "delete", "submit", "cancel", "amend",
	"report", "export", "import", "print", "email", "share", "select", "if_owner",
)


def _granted(rows, role):
	out = {}
	for row in rows:
		if row.get("role") != role:
			continue
		level = row.get("permlevel", 0)
		out.setdefault(level, set()).update(r for r in RIGHTS if row.get(r))
	return out


class TestHufAdminPermissionMatrix(unittest.TestCase):
	def test_admin_is_superset_of_manager_on_every_doctype(self):
		problems = []
		for path in sorted(DOCTYPE_ROOT.glob("*/*.json")):
			try:
				data = json.loads(path.read_text())
			except ValueError:
				continue
			if not isinstance(data, dict) or data.get("doctype") != "DocType":
				continue
			rows = data.get("permissions", [])
			manager = _granted(rows, "Huf Manager")
			admin = _granted(rows, "Huf Admin")
			for level, rights in manager.items():
				missing = rights - admin.get(level, set())
				if missing:
					problems.append(f"{path.parent.name} permlevel {level}: {sorted(missing)}")
		self.assertEqual(problems, [])


if __name__ == "__main__":
	unittest.main()
