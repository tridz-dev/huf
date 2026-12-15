---
card_id: users-and-roles
title: "Users and Roles"
aliases: ["add user", "create user", "invite user", "assign role", "user access", "disable user"]
route: /app/user
doctypes: [User, Role]
required_role: System Manager
---
Card: users-and-roles (users and roles)
## When
User wants to add a person, grant a role, or disable an account.

## Steps
1. Open `User`, New.
2. Set `email`, `first_name`, `last_name`, `send_welcome_email`.
3. Save, then add rows in the `roles` table (`Has Role`), or set `role_profile_name`.
4. Set `user_type` (System User for desk access) and `enabled`.
5. For a new custom role, create a `Role` (`role_name`, `desk_access`).

## Agent can apply
Create `User` and add roles with write permission after the user confirms the person and role list. Do not set passwords (`new_password`); the welcome email handles it. Confirm before `enabled` off.

## Verify
Open the User, Roles tab lists the roles; the person can log in and sees the expected modules.

## Pitfalls
- Granting System Manager gives near-full access; confirm explicitly.
- Role alone does not grant data access: check role-permissions and user-permissions.
- Disable (`enabled`) rather than delete users with history.
