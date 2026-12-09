"""Take back the default ``Huf Manager`` from System Users who are not System Managers.

Earlier versions gave every System User ``Huf Manager`` + ``Huf Gateway User``. Now only the
gateway role (enough for DeskAI chat/inline/voice) is default. This removes Huf Manager only where
the Huf User Role record has ``granted_by_default=1`` and the user lacks System Manager; explicit
assignments are untouched. Re-running is a no-op.
"""

import frappe

from huf.huf.doctype.huf_user_role.huf_user_role import revoke_unearned_default_managers


def execute():
	frappe.flags.huf_skip_default_roles = True
	try:
		revoke_unearned_default_managers()
	finally:
		frappe.flags.huf_skip_default_roles = False
