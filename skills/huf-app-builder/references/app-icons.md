# Icons for generated Frappe apps

Every workspace, sidebar row, DocType and report gets an explicit icon. Never leave the default; a default or repeated icon makes the sidebar unreadable.

## Rules

1. Icons are unique within one app's sidebar, counting the header icon and the Home row.
2. Pick by the item's role:
   - Entity nouns: book -> `book-open`, person -> `users`, asset -> `package`.
   - Transactions: loan -> `arrow-left-right`, claim -> `receipt`.
   - Reports by intent: overdue -> `alarm-clock`, due soon -> `calendar-days`, active -> `list-checks`, pending -> `hourglass`, history -> `history`.
3. Use only names in Frappe v16's Lucide sprite: `frappe/public/icons/lucide/icons.svg` (one `<symbol id="icon-NAME">` per icon; `aliases.json` sits beside it). Check a name with `rg 'id="icon-NAME"' <bench>/apps/frappe/frappe/public/icons/lucide/icons.svg`.
4. Set every field the UI reads:
   - Workspace: `icon` and `indicator_color`.
   - DocType: `icon`.
   - Workspace Sidebar: `header_icon`, and `icon` on every row in `items`.
   - Desktop Icon (icon-grid sites): `icon` and `bg_color`.

## Check

`python3 scripts/check_icons.py --sprite <bench>/apps/frappe/frappe/public/icons/lucide/icons.svg <sidebar.json> <workspace.json> <doctype.json> ...` fails on missing, duplicate (per file) or unknown icons.
