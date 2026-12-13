"""Messages, tier labels and result shaping for the remote-sites wizard API (split from huf/api/remote_sites.py)."""

from huf.ai.remote_site import policy

MANAGER_ROLES = ("System Manager", "Huf Manager")
TOOL_MODES = ("read_only", "read_write")

# Plain-language text per probe/binding error code (UX.md section 4). No jargon, always a next step.
FRIENDLY_MESSAGES = {
	"bad_key": "The site did not accept this key and secret. Check for extra spaces. If you regenerated the keys, the old secret stops working: generate new keys and paste both.",
	"whoami_failed": "The site did not accept this key and secret. Check for extra spaces, or generate new keys and paste both.",
	"no_mcp_access": "This user is not allowed to use MCP. On your site, give the user the 'Desk User' role (or an MCP role your admin allowed), then check again.",
	"mcp_disabled": "Your site is there, but MCP seems to be switched off (or the site is older than version 16). Open System Settings on your site, tick 'Enable MCP', save, then check again.",
	"unreachable": "We cannot reach this site. Check the address for typos and that the site is running, then try again.",
	"roles_failed": "We could not read this user's roles from your site, so we cannot tell what the key can do. Make sure the user can open its own User record, then check again.",
	"not_frappe": "We reached a server but could not find the connection point. Use only the site address, without anything after .com.",
	"dns_error": "We cannot find this site. The address may have a typo, or its DNS record is missing. Check the address and try again.",
	"ssrf_blocked": "Huf is not allowed to connect to that address. Use the public https address of your site.",
	"mcp_failed": "Your site's MCP connection did not answer correctly. Check that MCP is enabled and the site is on version 16 or later.",
	"builder_blocked": "This key can change your site's structure or permissions (for example it belongs to an administrator or can edit DocTypes, roles or scripts). Agents cannot use it. Create a limited user on your site and use that key instead.",
	"not_tested": "This key has not been checked yet. Run the check first.",
	"revoked": "This key was revoked. Add a new key.",
	"tls_error": "The site's security certificate cannot be trusted (it may be expired, for another name, or self-signed). Ask the site owner to renew or fix the certificate, then try again.",
	"timeout": "Your site took too long to answer. It may be busy or asleep. Try again in a minute.",
	"label_exists": "This site already has a key with that name. Choose another name, or choose Replace key to swap the old key for this one.",
}
UNKNOWN_MESSAGE = "Something unexpected happened. Check your site address and key, then try again."

TIER_LABELS = {
	policy.TIER_READ_ONLY: "Read only: can look at data, cannot change anything.",
	policy.TIER_DATA: "Data: can read and change documents the user's roles allow.",
	policy.TIER_DESIGNER: "Designer: can also build reports, dashboards and pages, but not change the site's structure.",
	policy.TIER_BUILDER: "Builder: can change the site's structure or permissions. Blocked for agents.",
}


def friendly_message(code):
	"""Plain-language text for an error code (never the raw remote text)."""
	return FRIENDLY_MESSAGES.get(code, UNKNOWN_MESSAGE)




def _credential_status(row):
	"""Public view of a credential row: tier badge and bindability, no key or secret."""
	problem = policy.check_bindable(row.get("tier"), row.get("escalation_capable"), row.get("revoked"))
	if not row.get("tier"):
		# A failed probe stores its error code in probe_reasons: show that, not "not checked yet".
		last = (row.get("probe_reasons") or "").strip()
		code = last if row.get("probed_at") and last in FRIENDLY_MESSAGES else "not_tested"
	elif row.get("revoked"):
		code = "revoked"
	elif problem:
		code = "builder_blocked"
	else:
		code = ""
	return {
		"name": row.get("name"),
		"site": row.get("site"),
		"label": row.get("label"),
		"tier": row.get("tier") or "",
		"tier_label": TIER_LABELS.get(row.get("tier") or "", ""),
		"bindable": not problem,
		"error_code": code,
		"friendly_message": friendly_message(code) if code else "",
		"remote_user": row.get("remote_user") or "",
		"remote_roles": [r for r in (row.get("remote_roles") or "").split("\n") if r],
		"probed_at": str(row.get("probed_at") or "").split(".")[0],
		"revoked": 1 if row.get("revoked") else 0,
	}


def probe_result(probe):
	"""Map a ``binding.run_probe_for`` result to the wizard's ``{tier, bindable, error_code, friendly_message, ...}``."""
	if not probe.get("success"):
		code = probe.get("error_code") or "unknown"
		return {
			"tier": "",
			"bindable": False,
			"error_code": code,
			"friendly_message": friendly_message(code),
			"reasons": [],
		}
	tier = probe.get("tier") or ""
	problem = policy.check_bindable(tier, probe.get("escalation_capable"))
	code = "builder_blocked" if problem else ""
	return {
		"tier": tier,
		"tier_label": TIER_LABELS.get(tier, ""),
		"bindable": not problem,
		"error_code": code,
		"friendly_message": friendly_message(code) if code else "",
		"remote_user": probe.get("remote_user") or "",
		"remote_roles": list(probe.get("remote_roles") or []),
		"reasons": list(probe.get("reasons") or []),
		"readable_doctypes": list(probe.get("readable_doctypes") or [])[:50],
		"writable_doctypes": list(probe.get("writable_doctypes") or [])[:50],
	}
