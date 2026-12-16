---
card_id: system-settings
title: "System Settings"
aliases: ["language", "timezone", "date format", "session expiry", "two factor", "global settings"]
route: /app/system-settings
doctypes: [System Settings]
required_role: System Manager
---
Card: system-settings (system settings)
## When
User wants site-wide language, time zone, formats, security or login behavior changed.

## Steps
1. Open `System Settings`.
2. Locale: `language`, `time_zone`, `date_format`, `time_format`, `number_format`, `first_day_of_the_week`, `country`.
3. Security: `session_expiry`, `enable_two_factor_auth`, `two_factor_method`, `enable_password_policy`, `minimum_password_score`, `deny_multiple_sessions`.
4. Other: `enable_scheduler`, `backup_limit`, `max_file_size`.
5. Precision: see currency-and-float-precision.

## Agent can apply
Update individual fields with write permission after confirmation (site-wide; security fields affect all users). Never change security fields silently.

## Verify
Reload the desk; formats apply; log out/in for session or 2FA changes.

## Pitfalls
- Locking out: `enable_two_factor_auth` or password policy changes affect everyone on next login.
- `number_format` can be overridden by the Currency when `use_number_format_from_currency` is on.
- `enable_scheduler` is better managed by the site admin.
