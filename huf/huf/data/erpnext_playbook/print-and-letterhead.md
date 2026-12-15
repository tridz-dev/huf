---
card_id: print-and-letterhead
title: "Print Formats and Letterhead"
aliases: ["letterhead", "company logo on invoice", "print format", "invoice template", "pdf layout", "print settings"]
route: /app/letter-head
doctypes: [Letter Head, Print Format, Print Settings, Company]
required_role: System Manager
---
Card: print-and-letterhead (print and letterhead)
## When
User wants their logo/header on prints or a customized print layout.

## Steps
1. Create `Letter Head`: `letter_head_name`, `source` (`Image` or `HTML`), `image`, `align`, `footer_source`, `footer_image`.
2. Tick `is_default`, or set `default_letter_head` on the `Company`.
3. Print Settings (`/app/print-settings`): `with_letterhead`, `pdf_page_size`, `font`, `allow_print_for_draft`.
4. Custom layout: `Print Format` (`/app/print-format`) via Print Format Builder; set as default in Customize Form `default_print_format`.

## Agent can apply
Create `Letter Head` and update Print Settings with write permission; attaching the logo file may need the user to upload. Print Format builder design is UI-only.

## Verify
Open any invoice, Print preview with the letterhead chosen: header, footer, page size correct.

## Pitfalls
- Drafts print with a Draft heading unless `add_draft_heading` is off.
- Image size via `image_height`/`image_width`.
- Standard print formats cannot be edited: duplicate first.
