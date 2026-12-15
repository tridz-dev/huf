---
card_id: user-permissions
title: "User Permissions"
aliases: ["restrict access", "limit user to company", "restrict by warehouse", "data access", "allow only"]
route: /app/user-permission
doctypes: [User Permission, System Settings]
required_role: System Manager
---
Card: user-permissions (user permissions)
## When
User wants to restrict a user to specific records (company, warehouse, territory, cost center).

## Steps
1. Open `User Permission`, New.
2. Set `user`, `allow` (the DocType to restrict by, e.g. Company), `for_value` (the record).
3. Use `apply_to_all_doctypes`, or untick it and set `applicable_for` for one DocType.
4. Tick `is_default` to prefill that value.
5. Use `hide_descendants` to exclude child nodes of tree records.

## Agent can apply
Create `User Permission` rows with write permission after confirming user and value. Removing a row widens access: confirm.

## Verify
Log in as the user (or Impersonate if allowed): link pickers show only the allowed values.

## Pitfalls
- Applies only if the role has the DocType's permission to begin with.
- `apply_strict_user_permissions` in System Settings changes empty-field behavior.
- Multiple values for one `allow` DocType give the user all of them.
