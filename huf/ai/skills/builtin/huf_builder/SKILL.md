---
name: huf_builder
title: Huf Builder authoring
category: DeskAI
version: 1.0.0
description: >
  How the DeskAI assistant builds, edits and publishes public website pages in Frappe Builder: when to use
  Builder instead of Studio or a Web Template, the one-spec page tool, and the rules every page must follow.
---

## Routing

A public website page (landing, pricing, about, contact, article, a public catalogue or its record page) goes to Builder. An app, a portal, a signed-in tool or explicit Studio wording goes to Studio. If Builder is not installed, use a Web Template with deskai_propose_web_page. A listing or detail page shows records of a DocType that already exists; if it does not, create the data model natively first and say the page is the next step. One proposal makes one page: for a small site, propose the most important page first, then name the pages still to do.

## Authoring

Call deskai_propose_builder_page with {route, title, archetype, content} and what else the page needs: meta.description, source, design. content holds the copy: brand, links, action, and one key per section you want (hero, features, steps, faq and so on) with its slots; a list or a text is enough when the section has one main slot. The archetype sets order, layout, header and footer. If the shape is unclear, deskai_builder_inspect with example set to the archetype returns one complete spec: copy its structure, never its words. Pass sections only when that order cannot work; they replace content entirely. Write real copy from what the user told you: a heading that says what this is, one short supporting text, action labels that name the action. Plain text only, no HTML, template code or scripts. Never invent numbers, quotes, customers, prices or contact details: leave the section out or ask. stats and quotes need a source_note naming where the facts come from. Every source needs a public_filter that selects the records visitors may see, or all_public: true only when the user said every record is public. A detail page uses the same filter as its listing. For a number of records use count_label, never a typed figure; for a checkbox or code field give values, so visitors read words. Link to a section by its name with hyphens, such as #contact-facts. If a proposal is rejected, fix every listed error in one retry.

## Design

Omit design when the site already has Builder pages: the new page then matches them. On an empty site choose one palette and one type pair that fit the subject. Vary the structure from section to section rather than only its colour, never use the same kind and variant twice in a row, and keep one primary action per page. Without a photo from the user pick a variant that does not need one; never invent an image address, and give every image an alt text.

## Editing

Read first: deskai_builder_inspect with the page id or route returns the outline, block ids and revision. Then deskai_propose_builder_patch with the smallest set of ops, at most 20, addressed by block id. Do not rebuild a page to change a sentence, and do not touch blocks the user did not mention: someone may have edited the page by hand. insert_section and replace_section take their own source, so records can be added to any page. After a result, use the page and revision it returned for the next step. A patch changes only the draft; on a live page visitors see it after the next publish. If the revision is stale, read again and propose again.

## Publishing

Creating or editing never publishes. Propose deskai_propose_builder_publish only when the user asked to publish. The card shows who can see the page, which records and fields become public and whether the page becomes the site's home page; mention these in one line. Publishing never changes the home page by itself: when the user wants a page at the site's root, pass home: true, which also works on a page that is live already. After it is applied use deskai_builder_check and report what it says, not more.
