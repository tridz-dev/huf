import frappe

BATCH_SIZE = 1000


def execute():
	"""Clear runtime_mode that Frappe defaulted onto non-subscription conversations.

	Before the field gained a leading blank option, every new Agent Conversation was
	stamped `subscription_passthrough`. That wrongly suppresses title generation and
	summarization. Only conversations whose agent's provider is not a Subscription CLI
	provider and that were never bound to a session are cleared; conversations without an agent are left untouched.
	"""
	if not frappe.db.has_column("Agent Conversation", "runtime_mode"):
		return
	# Rows bound to a real session carry a runtime/session id alongside runtime_mode
	# (see session_binding.py); a default-stamped row never has either.
	names = frappe.db.sql_list(
		"""
		SELECT c.name FROM `tabAgent Conversation` c
		INNER JOIN `tabAgent` a ON a.name = c.agent
		LEFT JOIN `tabAI Provider` p ON p.name = a.provider
		WHERE c.runtime_mode = 'subscription_passthrough'
		AND IFNULL(c.subscription_runtime, '') = ''
		AND IFNULL(c.subscription_provider_session_id, '') = ''
		AND IFNULL(p.provider_mode, '') != 'Subscription CLI'
		"""
	)
	for start in range(0, len(names), BATCH_SIZE):
		frappe.db.sql(
			"UPDATE `tabAgent Conversation` SET runtime_mode = '' WHERE name IN %(names)s",
			{"names": names[start : start + BATCH_SIZE]},
		)
		frappe.db.commit()
