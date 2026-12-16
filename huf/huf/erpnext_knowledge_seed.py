# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""
Seeds the bundled ERPNext documentation (docs.frappe.io/erpnext — Setup, Data
Model, Configurations, Buying, Selling, Stock, Website) as an optional,
opt-in Skill + Knowledge Source per section.

This mirrors the app-seeding contract used elsewhere in Huf (`Knowledge
Source` seeded via config, `Skill` seeded via a manifest, `skill_knowledge`
linking the two with a Mandatory/Optional mode) but is wired directly from
`huf.install.after_migrate()` rather than through the `huf/knowledge/*.json`
app-seeding scanner in `huf.ai.app_seeding.scanner`, because that scanner
explicitly skips the `huf` app itself (`find_seed_dirs()` — "Skips 'huf'
itself"; it only scans *other* installed apps for a `huf/` seed directory).
Since this content ships as part of Huf, not a third-party provider app, it
seeds itself directly here instead.

Deliberately opt-in: every seeded Skill has `auto_load = 0` and is not
attached to any Agent by this function. A user (or agent builder) attaches
the skill to an Agent themselves via Agent > Skills, which is what makes the
knowledge base "optionally addable," not on-by-default.

Playbook (`erpnext-setup-playbook` / `erpnext_setup_playbook`): short setup
"cards" under data/erpnext_playbook/. Unlike the doc sections above it is kept
in sync with the shipped files on every migrate:
- A Knowledge Input is updated (and re-indexed by Knowledge Input's own
  edit hook) when its card's text changes, compared via the SHA-256 of the
  text, which is already stored in the read-only `source_hash` field.
- Inputs for cards that no longer ship are deleted.
- The Skill's instructions are generated at seed time from the cards' front
  matter (`card_id` + `title`). They are refreshed when the generated text
  changes, but only if the stored instructions still hash to the value we
  last generated (kept in the site default `huf_erpnext_playbook_skill_hash`),
  so a user's edits to the skill are never overwritten. With no stored hash
  (unknown history) the skill is left alone.

Idempotent: safe to call on every `bench migrate`.
- Knowledge Source: created only if a record with that `source_name` doesn't
  already exist (never overwritten after creation).
- Skill: created only if a record with that `skill_name` doesn't already
  exist (never overwritten after creation, so a user's own edits to an
  auto-loaded skill are not clobbered by a later migrate).
- Knowledge Input: created only if a record with that Knowledge Source +
  file_name combination doesn't already exist yet. Knowledge Input's own
  `after_insert` hook (`huf.ai.knowledge.indexer.process_knowledge_input`)
  performs chunking/indexing — this module only creates the raw text
  records and never reimplements that pipeline.
"""

import hashlib
import os

import frappe

logger = frappe.logger("huf")

# knowledge_search on these sources runs against sqlite_fts (keyword search, no embeddings -- see
# the "knowledge_type" comment below for why). Keyword search only matches terms that actually
# appear in the text, so a query in the user's own words can miss a chunk that says the same thing
# differently. Appended to every section's instructions so the agent compensates for that instead
# of concluding "no docs on this" after one literal query.
FTS_SEARCH_GUIDANCE = (
	"\n\nThis knowledge search is keyword-based (FTS), not semantic -- it only matches terms "
	"that literally appear in the text, so it won't catch a paraphrase on its own. If your first "
	"query returns nothing useful, don't conclude the docs don't cover it: retry with the exact "
	"ERPNext DocType or field name (e.g. 'Sales Order' not 'customer order'), try synonyms and "
	"related terms the user's question implies, and try 2-3 different phrasings of the same "
	"question before giving up on a topic that's plausibly in scope for this section."
)

# One Knowledge Source + Skill per scraped section. Keys match the directory
# names under huf/huf/data/erpnext_docs/.
SECTIONS = {
	"setup": {
		"source_name": "erpnext-setup-docs",
		"skill_name": "erpnext_setup",
		"title": "ERPNext: Setup",
		"description": "Company setup, fiscal year, chart of accounts, users, and initial ERPNext configuration.",
		"instructions": (
			"You have access to ERPNext's official Setup documentation via knowledge search. "
			"Use it to answer questions about Company setup, Fiscal Year, Chart of Accounts, "
			"users, and the recommended order of initial ERPNext configuration. Cite the "
			"specific DocType or page when giving setup steps."
		),
	},
	"data-model": {
		"source_name": "erpnext-data-model-docs",
		"skill_name": "erpnext_data_model",
		"title": "ERPNext: Data Model",
		"description": "Core ERPNext DocTypes, how records relate, and the underlying data model.",
		"instructions": (
			"You have access to ERPNext's official Data Model documentation via knowledge "
			"search. Use it to answer questions about how ERPNext's core DocTypes relate to "
			"each other and the underlying data model. Cite the specific DocType or page when "
			"explaining relationships."
		),
	},
	"configurations": {
		"source_name": "erpnext-configurations-docs",
		"skill_name": "erpnext_configurations",
		"title": "ERPNext: Configurations",
		"description": "Settings and configuration pages across ERPNext modules.",
		"instructions": (
			"You have access to ERPNext's official Configurations documentation via knowledge "
			"search. Use it to answer questions about module settings and configuration options "
			"across ERPNext. Cite the specific DocType or page when giving setup steps."
		),
	},
	"buying": {
		"source_name": "erpnext-buying-docs",
		"skill_name": "erpnext_buying",
		"title": "ERPNext: Buying",
		"description": "Suppliers, Request for Quotation, Purchase Orders, Purchase Receipts, and buying settings.",
		"instructions": (
			"You have access to ERPNext's official Buying documentation via knowledge search. "
			"Use it to answer questions about Suppliers, Request for Quotation, Purchase Orders, "
			"Purchase Receipts, and buying settings. Cite the specific DocType or page when "
			"giving setup steps."
		),
	},
	"selling": {
		"source_name": "erpnext-selling-docs",
		"skill_name": "erpnext_selling",
		"title": "ERPNext: Selling",
		"description": "Customers, Quotations, Sales Orders, pricing, sales teams and commissions.",
		"instructions": (
			"You have access to ERPNext's official Selling documentation via knowledge search. "
			"Use it to answer questions about Customers, Quotations, Sales Orders, Delivery "
			"Notes, pricing rules, price lists, sales persons/partners, and loyalty programs. "
			"Cite the specific DocType or page when giving setup steps."
		),
	},
	"stock": {
		"source_name": "erpnext-stock-docs",
		"skill_name": "erpnext_stock",
		"title": "ERPNext: Stock",
		"description": "Warehouses, stock entries, valuation, batches/serial numbers, and inventory settings.",
		"instructions": (
			"You have access to ERPNext's official Stock documentation via knowledge search. "
			"Use it to answer questions about Warehouses, Stock Entries, stock valuation "
			"methods, Batches, Serial Numbers, and inventory settings. Cite the specific "
			"DocType or page when giving setup steps."
		),
	},
	"website": {
		"source_name": "erpnext-website-docs",
		"skill_name": "erpnext_website",
		"title": "ERPNext: Website",
		"description": "ERPNext's website/e-commerce module, item groups on the web, and portal settings.",
		"instructions": (
			"You have access to ERPNext's official Website documentation via knowledge search. "
			"Use it to answer questions about ERPNext's website/e-commerce module, item groups "
			"on the web, and portal settings. Cite the specific DocType or page when giving "
			"setup steps."
		),
	},
	"manufacturing": {
		"source_name": "erpnext-manufacturing-docs",
		"skill_name": "erpnext_manufacturing",
		"title": "ERPNext: Manufacturing",
		"description": "Bill of Materials, Work Orders, Job Cards, workstations, operations, and manufacturing settings.",
		"instructions": (
			"You have access to ERPNext's official Manufacturing documentation via knowledge "
			"search. Use it to answer questions about Bill of Materials, Work Orders, Job "
			"Cards, Workstations, Operations, Production Plans, and manufacturing settings. "
			"Cite the specific DocType or page when giving setup steps."
		),
	},
	"accounting": {
		"source_name": "erpnext-accounting-docs",
		"skill_name": "erpnext_accounting",
		"title": "ERPNext: Accounting",
		"description": "Chart of accounts, journal entries, invoices, payments, taxes, budgets, and accounting settings.",
		"instructions": (
			"You have access to ERPNext's official Accounting documentation via knowledge "
			"search. Use it to answer questions about the Chart of Accounts, Journal Entries, "
			"Sales and Purchase Invoices, Payment Entries, taxes, budgets, and accounting "
			"settings. Cite the specific DocType or page when giving setup steps."
		),
	},
	"customization": {
		"source_name": "erpnext-customization-docs",
		"skill_name": "frappe_customization",
		"title": "Frappe: Customization",
		"description": "Roles and permissions, naming series, Customize Form, Custom Fields, and Frappe Studio.",
		"instructions": (
			"You have access to Frappe framework customization documentation via knowledge "
			"search. Use it to answer questions about roles and permissions, naming series, "
			"Customize Form, Custom Fields, Property Setters, and Frappe Studio. Cite the "
			"specific DocType or page when giving setup steps."
		),
	},
}

PLAYBOOK = {
	"source_name": "erpnext-setup-playbook",
	"skill_name": "erpnext_setup_playbook",
	"title": "ERPNext: Setup Playbook",
	"description": "Short task cards for common ERPNext setup jobs: exact route, fields, steps, and checks.",
	"data_subdir": "erpnext_playbook",
	"hash_default_key": "huf_erpnext_playbook_skill_hash",
}

SKILL_CATEGORY = "erpnext-docs"
SKILL_CATEGORY_LABEL = "ERPNext Docs"


def _data_dir():
	return os.path.join(frappe.get_app_path("huf"), "huf", "data", "erpnext_docs")


def _ensure_skill_category():
	if frappe.db.exists("Skill Category", SKILL_CATEGORY_LABEL):
		return
	try:
		frappe.get_doc({
			"doctype": "Skill Category",
			"category_name": SKILL_CATEGORY_LABEL,
		}).insert(ignore_permissions=True)
	except Exception as e:
		logger.warning(f"Failed to create Skill Category '{SKILL_CATEGORY_LABEL}': {e!s}")


def _ensure_knowledge_source(section_key, cfg):
	source_name = cfg["source_name"]
	if frappe.db.exists("Knowledge Source", source_name):
		return
	try:
		frappe.get_doc({
			"doctype": "Knowledge Source",
			"source_name": source_name,
			"description": cfg["description"],
			# sqlite_fts requires no embedding-provider configuration, so the
			# bundled docs are searchable immediately on any site, with zero
			# setup. (Deviation from KNOWLEDGE_SKILL_PLAN.md, which specified
			# sqlite_hybrid — that requires an embedding_model/provider to be
			# configured before the source even validates, which would make
			# `after_migrate` seeding fail on a fresh site with no AI
			# Provider configured yet. sqlite_fts is Knowledge Source's own
			# documented zero-config fallback used elsewhere in this file,
			# e.g. huf.ai.app_seeding.loaders.upsert_knowledge's default.)
			"knowledge_type": "sqlite_fts",
			"scope": "Site",
		}).insert(ignore_permissions=True)
	except Exception as e:
		logger.warning(f"Failed to create Knowledge Source '{source_name}': {e!s}")


def _ensure_skill(section_key, cfg):
	skill_name = cfg["skill_name"]
	if frappe.db.exists("Skill", skill_name):
		return
	try:
		frappe.get_doc({
			"doctype": "Skill",
			"skill_name": skill_name,
			"title": cfg["title"],
			"skill_category": SKILL_CATEGORY_LABEL,
			"description": cfg["description"],
			"status": "Active",
			# "Local", not "App Provided": sync_app_skills deletes any App Provided skill that
			# no app hook declares, which removed these skills on every migrate.
			"source_type": "Local",
			# Opt-in, not on-by-default: this skill is never auto-loaded into
			# every agent's context, and this function never attaches it to
			# any Agent. A user opts an agent into it via Agent > Skills.
			"auto_load": 0,
			"instructions": cfg["instructions"] + FTS_SEARCH_GUIDANCE,
			"skill_knowledge": [
				{
					"knowledge_source": cfg["source_name"],
					"mode": "Optional",
					"max_chunks": 6,
					"token_budget": 3000,
					"description": cfg["description"],
				}
			],
		}).insert(ignore_permissions=True)
	except Exception as e:
		logger.warning(f"Failed to create Skill '{skill_name}': {e!s}")


def _seed_knowledge_inputs_for_section(section_key, cfg):
	source_name = cfg["source_name"]
	if not frappe.db.exists("Knowledge Source", source_name):
		# Knowledge Source seeding failed or hasn't landed yet this pass;
		# skip content for this section rather than creating orphaned inputs.
		return 0

	section_dir = os.path.join(_data_dir(), section_key)
	if not os.path.isdir(section_dir):
		logger.warning(f"ERPNext docs section directory missing: {section_dir}")
		return 0

	existing_file_names = {
		row.file_name
		for row in frappe.get_all(
			"Knowledge Input",
			filters={"knowledge_source": source_name},
			fields=["file_name"],
		)
	}

	created = 0
	for fname in sorted(os.listdir(section_dir)):
		if not fname.endswith(".md") or fname.startswith("INDEX"):
			continue
		if fname in existing_file_names:
			continue

		fpath = os.path.join(section_dir, fname)
		try:
			with open(fpath, "r", encoding="utf-8") as f:
				text = f.read()
		except OSError as e:
			logger.warning(f"Failed to read {fpath}: {e!s}")
			continue

		if not text.strip():
			continue

		try:
			doc = frappe.get_doc({
				"doctype": "Knowledge Input",
				"knowledge_source": source_name,
				"input_type": "Text",
				"text": text,
			})
			doc.insert(ignore_permissions=True)
			# file_name isn't a Knowledge Input field for Text inputs (that
			# field is only populated for File inputs by before_save()), so
			# stamp it ourselves as the idempotency key for this loop.
			frappe.db.set_value("Knowledge Input", doc.name, "file_name", fname, update_modified=False)
			created += 1
		except frappe.DuplicateEntryError:
			# Same content hash already exists under this source (Knowledge
			# Input.check_duplicate) — nothing to do.
			continue
		except Exception as e:
			logger.warning(f"Failed to seed Knowledge Input for {source_name}/{fname}: {e!s}")
			continue

	return created


# --- Playbook: pure helpers (no frappe access; unit-tested) -------------------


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


def _read_playbook_files():
	d = os.path.join(frappe.get_app_path("huf"), "huf", "data", PLAYBOOK["data_subdir"])
	if not os.path.isdir(d):
		logger.warning(f"ERPNext playbook directory missing: {d}")
		return {}
	files = {}
	for fname in sorted(os.listdir(d)):
		if not fname.endswith(".md") or fname.startswith("INDEX"):
			continue
		try:
			with open(os.path.join(d, fname), "r", encoding="utf-8") as f:
				text = f.read()
		except OSError as e:
			logger.warning(f"Failed to read {fname}: {e!s}")
			continue
		if text.strip():
			files[fname] = text
	return files


def _seed_playbook():
	"""Create/sync the playbook Knowledge Source, Skill and card inputs. Returns changed count."""
	cfg = PLAYBOOK
	files = _read_playbook_files()
	if not files:
		return 0

	_ensure_knowledge_source("playbook", cfg)
	source_name = cfg["source_name"]
	if not frappe.db.exists("Knowledge Source", source_name):
		return 0

	cards = sorted(card_summary(f, t) for f, t in files.items())
	_seed_playbook_skill(cfg, build_playbook_instructions(cards))

	existing = {
		row.file_name: (row.name, row.source_hash)
		for row in frappe.get_all(
			"Knowledge Input",
			filters={"knowledge_source": source_name},
			fields=["name", "file_name", "source_hash"],
		)
		if row.file_name
	}
	to_create, to_update, to_delete = plan_playbook_sync(files, existing)

	changed = 0
	for fname in to_create:
		try:
			doc = frappe.get_doc({
				"doctype": "Knowledge Input",
				"knowledge_source": source_name,
				"input_type": "Text",
				"title": card_summary(fname, files[fname])[0],
				"text": files[fname],
			})
			doc.insert(ignore_permissions=True)
			frappe.db.set_value("Knowledge Input", doc.name, "file_name", fname, update_modified=False)
			changed += 1
		except frappe.DuplicateEntryError:
			continue
		except Exception as e:
			logger.warning(f"Failed to seed playbook card {fname}: {e!s}")

	for fname, name in to_update:
		try:
			doc = frappe.get_doc("Knowledge Input", name)
			doc.text = files[fname]
			doc.title = card_summary(fname, files[fname])[0]
			# validate() recomputes source_hash and flags a re-index; on_update queues it.
			doc.save(ignore_permissions=True)
			changed += 1
		except Exception as e:
			logger.warning(f"Failed to update playbook card {fname}: {e!s}")

	for name in to_delete:
		try:
			frappe.delete_doc("Knowledge Input", name, ignore_permissions=True)
			changed += 1
		except Exception as e:
			logger.warning(f"Failed to delete stale playbook input {name}: {e!s}")

	return changed


def _seed_playbook_skill(cfg, instructions):
	skill_name = cfg["skill_name"]
	key = cfg["hash_default_key"]
	if not frappe.db.exists("Skill", skill_name):
		try:
			frappe.get_doc({
				"doctype": "Skill",
				"skill_name": skill_name,
				"title": cfg["title"],
				"skill_category": SKILL_CATEGORY_LABEL,
				"description": cfg["description"],
				"status": "Active",
				# "Local", not "App Provided" (see _ensure_skill).
				"source_type": "Local",
				"auto_load": 0,  # opt-in, like the doc sections
				"instructions": instructions,
				"skill_knowledge": [
					{
						"knowledge_source": cfg["source_name"],
						"mode": "Optional",
						"max_chunks": 3,
						"token_budget": 2000,
						"description": cfg["description"],
					}
				],
			}).insert(ignore_permissions=True)
			frappe.db.set_default(key, sha256_text(instructions))
		except Exception as e:
			logger.warning(f"Failed to create Skill '{skill_name}': {e!s}")
		return

	current = frappe.db.get_value("Skill", skill_name, "instructions") or ""
	if should_refresh_skill(current, frappe.db.get_default(key), instructions):
		frappe.db.set_value("Skill", skill_name, "instructions", instructions)
		frappe.db.set_default(key, sha256_text(instructions))


def seed_erpnext_knowledge():
	"""
	Idempotent entry point, wired to `after_migrate` in hooks.py.

	Ensures, per section (Setup/Data Model/Configurations/Buying/Selling/
	Stock/Website/Manufacturing/Accounting/Customization), then the playbook:
	  1. One Skill Category ("ERPNext Docs").
	  2. One Knowledge Source.
	  3. One opt-in (`auto_load: 0`) Skill linking to that Knowledge Source.
	  4. One Knowledge Input per bundled markdown file under that section,
	     which Knowledge Input's own after_insert hook chunks and indexes.
	Safe to call on every `bench migrate`.
	"""
	if not os.path.isdir(_data_dir()):
		logger.warning(f"ERPNext docs data directory not found, skipping seed: {_data_dir()}")
		return

	_ensure_skill_category()

	total_created = 0
	for section_key, cfg in SECTIONS.items():
		_ensure_knowledge_source(section_key, cfg)
		_ensure_skill(section_key, cfg)
		total_created += _seed_knowledge_inputs_for_section(section_key, cfg)

	total_created += _seed_playbook()

	if total_created:
		frappe.db.commit()
		logger.info(f"Seeded/updated {total_created} ERPNext docs Knowledge Input record(s)")
