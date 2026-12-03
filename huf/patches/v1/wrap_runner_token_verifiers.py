import frappe


def execute():
	"""SEC-FIXES: re-wrap legacy Runner Token verifiers with the server-side pepper (idempotent)."""
	from huf.ai.runtime.runners import WRAP_PREFIX, _pepper, wrap_verifier

	pepper = _pepper()
	for row in frappe.get_all("Runner Token", fields=["name", "token_id", "token_hash"]):
		h = row.token_hash or ""
		if not h or h.startswith(WRAP_PREFIX):
			continue
		try:
			wrapped = wrap_verifier(h, row.token_id or row.name, pepper)
		except ValueError:
			continue
		frappe.db.set_value("Runner Token", row.name, "token_hash", wrapped, update_modified=False)
