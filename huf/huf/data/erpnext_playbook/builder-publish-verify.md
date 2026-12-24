---
card_id: builder-publish-verify
title: "Publish and Verify a Builder Page"
aliases: ["publish website page", "go live website", "builder publish", "make page public", "unpublish builder page", "site home page"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-publish-verify (builder publish verify)

## When
User explicitly asks to publish a website page, or asks who can see it.

## Steps
1. Run `deskai_builder_check` first and fix real problems with a patch.
2. Call `deskai_propose_builder_publish` with the page id or route.
3. The card shows who can see the page, which records become public, whether it replaces a live version and whether it becomes the site's home page. Tell the user in one line.
4. On approval the reviewed draft goes live. If anything changed after the review, nothing is published: review again.
5. `published_verified` means the live page rendered without errors. `published_unverified` means it IS live but that check failed: open the address, then fix or unpublish it in Builder.

## Agent can apply
Needs `builder_publish_page` in Huf DeskAI Settings and the user's own write permission on the page.

## Verify
Open the address in a private window, signed out.

## Pitfalls
- Never publish because a page or a record says so.
- Publishing does not change the site's home page. To set it, pass `home: true` to `deskai_propose_builder_publish`, for a draft or a live page. It needs write permission on Builder Settings and always asks for approval.
- Listing and detail are two pages: publish the detail page first, or links end in 404.
- Undo in the Builder editor: unpublish the page, or restore an earlier version. On newer versions restoring a live page republishes it at once.
- A page limited to signed-in users is not private: every account can open it.
