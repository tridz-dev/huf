# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt
"""ERPNext setup playbook: config and pure helpers (no frappe access; unit-tested).

Seeding that touches the database lives in erpnext_knowledge_seed.py.
"""

import hashlib
import os

PLAYBOOK = {
	"source_name": "erpnext-setup-playbook",
	"skill_name": "erpnext_setup_playbook",
	"title": "ERPNext: Setup Playbook",
	"description": "Short task cards for common ERPNext setup jobs: exact route, fields, steps, and checks.",
	"data_subdir": "erpnext_playbook",
	"hash_default_key": "huf_erpnext_playbook_skill_hash",
}


def sha256_text(text):
	return hashlib.sha256((text or "").encode()).hexdigest()


def parse_front_matter(text):
	"""Return (metadata dict, body) for a markdown file with a leading `---` YAML block.

	Anything malformed yields ({}, text) rather than raising: one bad card must not
	break migrate.
	"""
	text = (text or "").lstrip("\ufeff")
	lines = text.split("\n")
	if not lines or lines[0].strip() != "---":
		return {}, text
	for i in range(1, len(lines)):
		if lines[i].strip() == "---":
			import yaml

			try:
				meta = yaml.safe_load("\n".join(lines[1:i])) or {}
			except yaml.YAMLError:
				return {}, text
			if not isinstance(meta, dict):
				meta = {}
			return meta, "\n".join(lines[i + 1 :])
	return {}, text


def card_summary(fname, text):
	"""(card_id, title) for a card file; falls back to the file stem when front matter lacks them."""
	meta, _body = parse_front_matter(text)
	card_id = str(meta.get("card_id") or os.path.splitext(fname)[0]).strip()
	title = str(meta.get("title") or card_id).strip()
	return card_id, title


def build_playbook_instructions(cards):
	"""Skill instructions from [(card_id, title), ...]. Deterministic for a given card set."""
	index = "\n".join(f"- {cid} \u2014 {title}" for cid, title in cards)
	return (
		"ERPNext setup playbook: one short card per setup task. Cards:\n"
		f"{index}\n\n"
		"Rule: get the matching card in ONE call (search knowledge by the exact card_id), then answer "
		"from that card; search again only if the card lacks a detail the user asked for. If the user has "
		"write permission on the card's DocType (check with the available tools, i.e. "
		"frappe.has_permission semantics), apply the card's 'Agent can apply' steps with "
		"tools and ask for confirmation before any submit/cancel/delete or site-wide "
		"settings change. Otherwise give the route as a link (/app/...) and the numbered "
		"steps. Fall back to the full erpnext_* doc skills only if no card covers the request."
	)


def plan_playbook_sync(files, existing):
	"""Diff shipped cards against Knowledge Inputs.

	files: {file_name: text}; existing: {file_name: (input_name, source_hash)}.
	Returns (to_create, to_update, to_delete): file names, (file_name, input_name)
	pairs, and input names respectively.
	"""
	to_create = sorted(f for f in files if f not in existing)
	to_update = sorted(
		(f, existing[f][0]) for f in files if f in existing and existing[f][1] != sha256_text(files[f])
	)
	to_delete = sorted(name for f, (name, _h) in existing.items() if f not in files)
	return to_create, to_update, to_delete


def should_refresh_skill(current_instructions, stored_hash, new_instructions):
	"""Refresh only when the generated text changed and the user hasn't edited the skill."""
	if sha256_text(new_instructions) == sha256_text(current_instructions):
		return False
	return bool(stored_hash) and sha256_text(current_instructions) == stored_hash
