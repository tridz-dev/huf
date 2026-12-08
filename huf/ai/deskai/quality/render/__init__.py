"""Optional headless render (not used by unit tests).

Attaching to the approval card: save each PNG as a private File (is_private=1, attached to the
DeskAI approval's target or a scratch doc) with `attach_screenshots`, and put the File URLs in
review["quality"]["screenshots"]. They sit beside the review notes, never inside the signed
action args, so approval hashes are unchanged. The card then renders them as image links.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("render.mjs")


def render_route(site_url: str, route: str, storage_state: str = "", out_dir: str | None = None, timeout: int = 120) -> dict:
	"""Render `route` at 1440 and 390 for the user whose Playwright storage state is given.

	Returns {"shots": [{"width", "path"}], "console": [...], "http_errors": [...]}.
	"""
	out = out_dir or tempfile.mkdtemp(prefix="deskai-render-")
	done = subprocess.run(  # noqa: S603
		["node", str(SCRIPT), site_url, route, out, storage_state],  # noqa: S607
		capture_output=True,
		text=True,
		timeout=timeout,
		check=True,
	)
	return json.loads(done.stdout.strip().splitlines()[-1])


def attach_screenshots(rendered: dict, attached_to: tuple[str, str]) -> list[str]:
	"""Store each PNG as a private File and return their URLs (for review notes, not signed args)."""
	import frappe

	urls = []
	for shot in rendered["shots"]:
		content = Path(shot["path"]).read_bytes()
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"quality-{shot['width']}.png",
				"attached_to_doctype": attached_to[0],
				"attached_to_name": attached_to[1],
				"is_private": 1,
				"content": content,
			}
		).insert(ignore_permissions=True)
		urls.append(file.file_url)
	return urls
