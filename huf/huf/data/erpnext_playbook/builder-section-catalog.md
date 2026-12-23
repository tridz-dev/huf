---
card_id: builder-section-catalog
title: "Builder Section Catalog"
aliases: ["builder sections", "section kinds", "hero section", "faq section", "pricing section", "page blocks builder"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-section-catalog (builder section catalog)

## When
You fill `content` or `sections` of a page spec, or insert or replace a section with a patch.

## Sections
- `nav` - brand, links, one action
- `footer` - brand, links, legal line
- `hero` - landing opening with the h1
- `page_header` - inner page opening with the h1
- `statement` - one strong sentence
- `features` - items with title and body
- `showcase` - pictures with captions
- `steps` - a process in order
- `stats` - figures; needs `source_note`
- `quotes` - quotes; needs `source_note`
- `collection` - records of a listing
- `record_header` - title and picture of one record
- `record_body` - long text of one record
- `facts` - label and value pairs
- `pricing` - `tiers` with name and price
- `faq` - questions and answers
- `team` - people and roles
- `timeline` - dated events
- `contact_facts` - email, phone, address, hours
- `form_link` - button to an existing Web Form
- `rich_text` - long text; `body` takes headings, lists and links
- `cta` - closing action
- `media` - one picture
- `not_found` - shown when the record is missing
- `product_ui` - a drawn product screen beside the text; use when there is no real picture of the software
- `logo_strip` - names of customers or partners as wordmarks; `credentials` lists certificates with what they cover
- `service_list` - services with what each covers; `areas` for eight or more
- `comparison` - options against the same questions, two to four; one `featured` option
- `integrations` - tools it connects to, only ones the user named; `groups` for many

## Steps
1. In `content` the kind is the key: `"faq": {heading, items}`. In `sections` and patches an item is `{kind, id?, variant?, ...slots}`. The anchor is the `id`, by default the kind with hyphens: `#contact-facts`.
2. An action is `{label, href}`; a picture is `{src, alt}`.
3. A wrong slot or variant is rejected with the allowed values. Fix all in one retry.

## Verify
Exactly one section holds the h1: `hero`, `page_header` or `record_header`.

## Pitfalls
- Text is plain: no HTML, no `{{ }}`.
- `source_note` is printed on the page. No real source, no section.
- `not_found`, `record_header` and `record_body` only work on a detail page.
