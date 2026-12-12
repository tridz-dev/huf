"""Call a function of a scripts/qa module inside a site: qa_exec.py SITE module.func ['{"kw": 1}'].

`bench execute` only imports functions from installed apps, so these helpers are run with the
bench's own python from <bench>/sites (the same way huf-ai-keys works). Commits on success.
"""

import importlib
import json
import sys

import frappe


def main(argv):
	site, target = argv[1], argv[2]
	kwargs = json.loads(argv[3]) if len(argv) > 3 else {}
	mod, func = target.rsplit(".", 1)
	frappe.init(site=site, sites_path=".")
	frappe.connect()
	try:
		getattr(importlib.import_module(mod), func)(**kwargs)
		frappe.db.commit()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(sys.argv)
