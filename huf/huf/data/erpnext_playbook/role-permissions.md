---
card_id: role-permissions
title: "Role Permissions"
aliases: ["doctype permissions", "who can edit", "who can submit", "permission manager", "give access to doctype", "permission level"]
route: /app/permission-manager
doctypes: [Custom DocPerm, DocPerm]
required_role: System Manager
---
Card: role-permissions (role permissions)
## When
User wants a role to read/write/create/submit/cancel a DocType, or asks why a user lacks access.

## Steps
1. Open Role Permissions Manager and choose the DocType.
2. Add a row for a `role` at `permlevel` 0.
3. Tick `read`, `write`, `create`, `delete`, `submit`, `cancel`, `amend`, `report`, `export`, `import`, `share`, `print`, `email` as needed.
4. Use `if_owner` to restrict to own documents.
5. Changes are stored as `Custom DocPerm` rows; use Reset to defaults to undo.

## Agent can apply
Create/update `Custom DocPerm` only with System Manager rights and after explicit confirmation. Otherwise give the route and the exact checkboxes.

## Verify
Log in as (or ask) a user with that role and open the DocType; also check `/app/permission-manager` shows the row.

## Pitfalls
- Standard doc permissions are overridden by Custom DocPerm once any exists.
- Submit needs `submit` on a submittable DocType; cancel needs `cancel`.
- A user may still be blocked by user-permissions.
