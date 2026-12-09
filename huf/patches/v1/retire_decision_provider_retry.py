# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Re-attempt the Decision Provider retirement on sites where it was left unfinished.

The first release of ``retire_decision_provider`` returned quietly when a Decision
Call or Decision Deployment referenced a Decision Provider with no AI Provider
match, so Frappe recorded it as done and never ran it again, even after the data
was fixed (``resolved_provider`` stayed empty and the DocType stayed). The patch
now raises in that case; this follow-up gives sites that already recorded the old
run one more attempt.

Like the original it raises while references are still unmapped, so it is not
recorded as done and the next ``bench migrate`` retries it. On a site where the
DocType is already retired it does nothing. Idempotent.
"""

from huf.patches.v1 import retire_decision_provider


def execute():
	retire_decision_provider.execute()
