---
card_id: builder-archetypes
title: "Builder Page Archetypes"
aliases: ["builder page types", "page spec", "listing page", "detail page", "pricing page", "about page", "contact page"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-archetypes (builder archetypes)

## When
User wants a new website page and you must pick its type and fill the spec.

## Archetypes
- `landing` - one offer and one main action; needs `features`, `steps`, `showcase`, `statement` or `pricing`
- `listing` - public records of a DocType; needs `source`
- `detail` - one record, opened from a listing; needs `source` and a route like `courses/:course`
- `about` - who is behind the business; needs `rich_text`, `statement`, `timeline` or `team`
- `pricing` - plans or rates with real prices; needs `pricing`
- `contact` - ways to reach the business; needs `contact_facts` or `form_link`
- `article` - one long text; needs `rich_text`
- `simple` - plain page such as a policy; needs `rich_text`

## Steps
1. Call `deskai_propose_builder_page` with `spec`. Required: `route`, `title`, `archetype`.
2. Put the copy in `content`: `brand`, `links` [{label, href}], `action` {label, href}, `legal`, and one key per section with its slots, e.g. `{"brand": "Kiln House", "hero": {"heading": "..."}, "steps": [{"title": "...", "body": "..."}]}`. The archetype sets order and layout. `brand` and `links` default to the last page built.
3. Optional: `meta.description`, `design`, `source`. A `sections` list gives full control and replaces `content`.
4. Route: a-z, 0-9, `-`, `_` and `/`, no leading slash. The first part cannot be a variable or a system path such as `app`, `api` or `login`. Only `detail` has a variable, and exactly one.
5. Unsure about the shape? `deskai_builder_inspect(example="listing")` returns a complete spec; every archetype has one, plus `landing-photo` and `landing-product`. Learn the format and write your own copy.

## Verify
The card shows title, address, page type and which records become public.

## Pitfalls
- A listing needs a `collection` section and a detail page a `record_header`; keep them when you pass your own sections.
- Set the listing's `source.detail_route` to the detail page's route. Create both, or record links end in 404.
- A route already used by another page, Web Page or Web Form is refused.
