---
card_id: email-account
title: "Email Account"
aliases: ["setup email", "smtp", "outgoing email", "incoming mail", "gmail", "sendgrid"]
route: /app/email-account
doctypes: [Email Account, Email Domain]
required_role: System Manager
---
Card: email-account (email account)
## When
User wants to send or receive email from the site.

## Steps
1. Open `Email Account`, New.
2. Set `email_id`, `email_account_name`, and `service` (or a `domain`).
3. Outgoing: `enable_outgoing`, `smtp_server`, `smtp_port`, `use_tls`, `login_id`, `default_outgoing`.
4. Incoming: `enable_incoming`, `email_server`, `use_imap`, `use_ssl`, `default_incoming`, `append_to`.
5. Credentials: `password`, or `auth_method` `OAuth` with `connected_app`.

## Agent can apply
Create the record with write permission, but the password must be entered by the user in the UI (never ask for it in chat). Test connection is UI-only.

## Verify
Save succeeds with validation; send a test email from a document (Email dialog) and check the Email Queue.

## Pitfalls
- Enable the scheduler for sending queued mail.
- Gmail/Outlook usually need app passwords or OAuth.
- Only one `default_outgoing` per account type.
