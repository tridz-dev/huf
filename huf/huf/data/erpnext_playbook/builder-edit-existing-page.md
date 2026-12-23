---
card_id: builder-edit-existing-page
title: "Edit an Existing Builder Page"
aliases: ["change website text", "edit builder page", "builder patch", "move section", "change heading website", "update landing page"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-edit-existing-page (builder edit existing page)

## When
User wants a change to a page that exists: a text, a link, a style, a section.

## Steps
1. `deskai_builder_inspect(page=<id or route>)` returns the outline with short block ids, `revision`, `published`, `has_draft` and `provenance`. Add `block` to see one block with its styles.
2. Call `deskai_propose_builder_patch` with `page`, `revision` and up to 20 `ops`:
   - `set_text {block, text}`
   - `set_style {block, style, device?}`: camelCase longhands with units, `null` removes one
   - `set_attr {block, name, value}`: href, src, alt, title, target, loading, aria-label
   - `insert_section {section, after?, source?}`
   - `move_section {block, after}`: `after: null` moves it to the top
   - `remove_section {block}`
   - `replace_section {block, section, source?}`
3. To add a list of records to any page, insert a `collection` with its own `source` (builder-data-binding). On a live page its records wait for the next publish.
4. All ops apply or none does. Approval saves the draft only.

## Verify
Read the page again: a new `revision`, `has_draft` true.

## Pitfalls
- `provenance` `customized` or `external` means a person changed or built the page. Touch only what was asked.
- On a live page visitors keep seeing the old version until the next publish.
- Text that comes from a record cannot be patched; change the record.
- Stale revision: read again, then propose again. An editor tab left open can still overwrite the draft, so ask the user to reload it.
- Route, page title and search description are not patchable; change them in Builder. To change the records of a section, replace it and give the new `source`.
