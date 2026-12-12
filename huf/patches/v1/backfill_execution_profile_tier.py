"""T01-PR2: backfill Execution Profile isolation_tier / provider (idempotent).

Built-in Trusted -> Trusted (it unlocks SSH/Docker by capability); every other
profile with no tier -> Restricted (current python sandbox reality). Emits a
migration report of agents whose attached SSH/Docker tooling would be rejected
once ``huf_enforce_isolation_tier`` is enabled.
"""

import frappe


def execute():
	if not frappe.db.has_column("Execution Profile", "isolation_tier"):
		return
	for row in frappe.get_all("Execution Profile", fields=["name", "isolation_tier", "provider", "is_builtin"]):
		updates = {}
		# Adding the column backfills existing rows with its default ("Restricted"), so an
		# existing built-in Trusted profile arrives here as Restricted, not blank.
		if row.is_builtin and row.name == "Trusted" and row.isolation_tier in (None, "", "Restricted"):
			updates["isolation_tier"] = "Trusted"
		elif not row.isolation_tier:
			updates["isolation_tier"] = "Trusted" if (row.is_builtin and row.name == "Trusted") else "Restricted"
		if not row.provider:
			updates["provider"] = "local_python"
		if updates:
			frappe.db.set_value("Execution Profile", row.name, updates, update_modified=False)
	report = build_report()
	if report:
		frappe.logger("huf").warning(f"[isolation-tier] migration report: {report}")
		frappe.log_error(title="Huf isolation tier migration report", message=frappe.as_json(report))


def build_report() -> list[dict]:
	"""Agents with allow_ssh / docker tool whose profile is below Trusted."""
	tiers = {p.name: p.isolation_tier for p in frappe.get_all("Execution Profile", fields=["name", "isolation_tier"])}
	out = []
	try:
		agents = frappe.get_all("Agent", filters={"allow_ssh": 1}, fields=["name", "execution_profile"])
	except Exception:
		agents = []
	for a in agents:
		tier = tiers.get(a.execution_profile, "Restricted")
		if tier != "Trusted":
			out.append({"agent": a.name, "profile": a.execution_profile, "tier": tier, "tool": "ssh"})
	try:
		for t in frappe.get_all("Agent Tool Function", filters={"tool_name": "docker_execution"}, pluck="name"):
			for ag in frappe.get_all("Agent Tool", filters={"tool": t}, pluck="parent"):
				prof = frappe.db.get_value("Agent", ag, "execution_profile")
				if tiers.get(prof, "Restricted") != "Trusted":
					out.append({"agent": ag, "profile": prof, "tier": tiers.get(prof, "Restricted"), "tool": "docker"})
	except Exception:
		pass
	return out
