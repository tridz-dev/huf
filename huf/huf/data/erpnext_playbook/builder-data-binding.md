---
card_id: builder-data-binding
title: "Builder Data and Public Records"
aliases: ["builder data", "public filter", "show records on website", "builder listing data", "expose records", "builder source"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-data-binding (builder data binding)

## When
A website page must show records of a DocType, or a list on a page is empty.

## Steps
1. Get the fields with `deskai_builder_inspect(doctypes=["Course"])`; it lists only fields that may be public and hints at the published field.
2. Fill `source`: `doctype`; `fields` with `title`, `meta` (up to 4), `summary`, `image`, and on a detail page `body` (long text) and `facts`; `public_filter`; `order_by` such as `title asc`; `limit` 1-50; `detail_route`; `key`.
3. `public_filter` is required, for example `{"published": 1}` or `{"status": ["in", ["Open"]]}`. Use `all_public: true` instead only when the user says every record may be public.
4. Use the same filter on listing and detail page. Otherwise a hidden record opens by its address.
5. A `meta` or `facts` entry can be `{field, label?, suffix?, values?}`: `{"field": "seats", "suffix": " seats"}`, `{"field": "is_free", "values": {"1": "Free", "0": "Paid"}}`. Never show raw 0 and 1.
6. `count_label` in `content`, or on a `hero` or `page_header` section, shows the live number: `"courses open now"`. Never type a count.
7. A patch can give one section its own `source`.
8. `key` is the field in the record's address, default `name`. Prefer a unique slug field.

## Verify
The approval names the DocType, fields and condition that become public. Read it to the user before they publish.

## Pitfalls
- The page's query runs without permission checks for every visitor, so the filter is the protection. DocType roles do not hide anything here.
- System, payment, HR and personal DocTypes and private fields are refused. Do not work around it.
- If some records are hidden from the user, they cannot author the page; someone who sees all of them must.
- An empty list means no record matches the filter now. New matching records appear by themselves.
- A DocType must exist first; create it natively, then the page.
