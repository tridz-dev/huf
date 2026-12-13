import frappe

BATCH_SIZE = 1000


def execute():
	"""Clear runtime_mode that Frappe defaulted onto non-subscription conversations.

	Before the field gained a leading blank option, every new Agent Conversation was
	stamped `subscription_passthrough`. That wrongly suppresses title generation and
	summarization. Only conversations whose agent's provider is not a Subscription CLI
	provider are cleared; conversations without an agent are left untouched.
	"""
	if not frappe.db.has_column("Agent Conversation", "runtime_mode"):
		return
	while True:
		names = frappe.db.sql_list(
			"""
			SELECT c.name FROM `tabAgent Conversation` c
			INNER JOIN `tabAgent` a ON a.name = c.agent
			LEFT JOIN `tabAI Provider` p ON p.name = a.provider
			WHERE c.runtime_mode = 'subscription_passthrough'
			AND IFNULL(p.provider_mode, '') != 'Subscription CLI'
			LIMIT %(limit)s
			""",
			{"limit": BATCH_SIZE},
		)
		if not names:
			break
		frappe.db.sql(
			"UPDATE `tabAgent Conversation` SET runtime_mode = '' WHERE name IN %(names)s",
			{"names": names},
		)
		frappe.db.commit()
