"""Context-specific app design pack: static prefix, self-check suffix, repair-only deep guidance.

Injected only for app-building intent with an authoring tool (see speed._tool_scoped_instructions).
The prefix is static text placed before the dynamic digest so prompt caching can reuse it; the
suffix mirrors quality/checks.py; REPAIR_GUIDE is attached only when quality checks report findings.
Disable with site config huf_deskai_design_pack = 0 (A/B switch).
"""

import frappe

FLAG = "huf_deskai_design_pack"
PREFIX = (
	"Quality bar: design like a careful product designer for the people who will use this daily. Pick the "
	"pattern from the job: work_queue when someone must act on items, browse_detail to find a record and read "
	"it, overview for counts and trends, board for status flow, schedule for dated work, entry for capture. "
	"Build for phone first: at most 3 table columns, one control row. With a work_queue, fill the desktop rail with a secondary list of the next useful records (due soon, recently changed). Name pages after the task, not the DocType."
)
SUFFIX = (
	"Before proposing, check: every page has a page_header and one primary action; no more than 4 stat cards; "
	"every list has an empty state with a CTA; no destination repeated; labels in sentence case with verbs on "
	"buttons. If the proposal returns quality findings, fix them once using the guidance returned."
)
REPAIR_GUIDE = (
	"Repair guide. Slot fills that work: work_queue: header 'Open requests', stat_cards 2 to 4 counts that "
	"change what to do next (Open, Overdue), data_table with a status badge and row_action 'Review'. "
	"browse_detail: search plus table of 3 columns, detail shows key fields then history. overview: 3 to 4 "
	"stat cards, one chart, one short list of what needs attention. board: columns are the status values, "
	"cards show title and owner. schedule: group by day, show time and title. entry: only required fields "
	"first, one Save button. Phone rules: max 3 columns, put secondary fields in the row detail, keep one "
	"primary action visible, no side-by-side controls beyond 2. Copy rules: sentence case; buttons start with "
	"a verb (Add member, Mark returned), never 'Submit' or 'OK'; empty states say what is missing and offer "
	"the next step ('No overdue loans. Add a loan to start tracking.'); no jargon, no exclamation marks; "
	"never show raw ids or snake_case field names. Fix only the reported findings and keep the rest."
)


def enabled() -> bool:
	return frappe.conf.get(FLAG, 1) not in (0, "0", False, "false", "False")
