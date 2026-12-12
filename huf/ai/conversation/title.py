"""Conversation title persistence helpers."""

import frappe


def _set_conversation_title_with_retry(conversation_name, title, max_retries=2):
    """Set conversation title, retrying on transient MariaDB deadlocks.

    The title generation runs in a background job that may race with the
    main request thread updating the same Agent Conversation row. A single
    short retry is usually enough to land the title without surfacing a
    non-critical error to the user.
    """
    import time

    for attempt in range(max_retries):
        try:
            frappe.db.set_value("Agent Conversation", conversation_name, "title", title)
            return  # noqa: TRY300
        except frappe.QueryDeadlockError:
            if attempt < max_retries - 1:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise
