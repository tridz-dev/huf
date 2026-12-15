---
card_id: studio-theme-and-design
title: "Studio Theme and Design Rules"
aliases: ["studio colors", "studio styling", "design tokens studio", "espresso theme", "studio mobile layout", "sentence case studio"]
route: /studio
doctypes: [Studio Page]
required_role: System Manager
---
Card: studio-theme-and-design (studio theme and design)

## When
User asks how a Studio page should look, or a style edit was rejected.

## Steps
1. Colors come from design tokens only: `var(--ink-gray-8)` for text, `var(--ink-gray-6)` for hints, `var(--ink-blue-5)`, `var(--ink-green-5)`, `var(--ink-amber-5)`, `var(--ink-red-5)` for tones. Never hex, rgb or named colors.
2. Sizes are short lengths (`16px`, `1rem`, `100%`) or keywords; no functions other than `var(--token)`.
3. Sentence case for titles, labels and buttons ("Open loans", not "Open Loans").
4. One primary action per page (header action or button).
5. Status columns use a badge. Every data table gets an empty state with a clear next step.
6. Mobile: tables render as list items on a phone, so keep 6 columns or fewer.

## Agent can apply
Archetypes already follow these rules. In patches use `set_style {target, style:{prop: token}}`; text via `set_text` (plain, no HTML).

## Verify
Open `/dev/<app>` at phone width and at desktop width.

## Pitfalls
- Raw HTML, `class`, `style` and `is` props are denied in `set_prop`.
- Stat strips take tones `gray`, `blue`, `green`, `orange`, `red`.
- Keep wording short; avoid jargon the end user does not know.
