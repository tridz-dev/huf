"""Test-run debugging: variable inspector, breakpoints and step rewind (T05-PR10).

Test runs only (``run_mode = Test``). A real run never records a snapshot, never stops at a breakpoint and cannot
be rewound. Switch the whole feature off with site config ``huf_flow_debug_enabled = 0``.
"""

import frappe


def enabled() -> bool:
	value = frappe.conf.get("huf_flow_debug_enabled")
	return True if value is None else str(value).strip().lower() not in ("0", "false", "")
