---
card_id: studio-edit-customized-page
title: "Edit a Customized Studio Page"
aliases: ["edit studio page", "patch studio page", "change studio block", "studio draft patch", "customized page edit", "studio provenance"]
route: /studio
doctypes: [Studio Page]
required_role: System Manager
---
Card: studio-edit-customized-page (studio edit customized page)

## When
User wants a small change to an existing Studio page: a label, a style, a filter, remove or add a block.

## Steps
1. Call `deskai_read_studio_page` (page, optional `component_id`, `depth`). It returns a compact tree (about 4 KB; `c` children, `s` component slot blocks), resources, variables, script length, a provenance flag (`huf_authored` or `customized`) and `modified`. Use `full=true` with `component_id` for one block's JSON.
2. Huf-authored page: prefer changing the params and recompiling. Customized page: patch only; never regenerate.
3. Call `deskai_propose_studio_patch` with up to 20 ops: `set_prop {target, prop, value}`, `set_style {target, style}`, `set_text {target, text}`, `set_filter {resource, field, operator, value}`, `remove {target}`, `insert {parent, kind, spec, index?}`.
4. The user approves the diff card. It writes `draft_blocks` only; publishing is separate.

## Agent can apply
Styles take design tokens only, such as `var(--ink-gray-8)`. `insert` accepts registry kinds that need no data bindings (see studio-block-catalog).

## Verify
Read the page again: the `modified` stamp moved and untouched siblings are unchanged.

## Pitfalls
- Human-only: page `script`, app source files (such as `router.js`), raw HTML, event handlers, raw colors, `{{ }}` beyond a thin accessor.
- A stale `modified` is rejected: re-read, then retry.
- The root `body` block cannot be removed; every `componentId` must stay unique.
- Standard (file-backed) pages are refused.
