---
card_id: studio-permissions-preview
title: "Studio Permissions and Preview"
aliases: ["studio preview 403", "dev route forbidden", "studio guest page", "who can see studio app", "something went wrong studio", "studio page read"]
route: /studio
doctypes: [Studio Page, Custom DocPerm]
required_role: System Manager
---
Card: studio-permissions-preview (studio permissions preview)

## When
A role user cannot open `/dev/<app>` ("Something went wrong"), or the user asks who can see a Studio page.

## Steps
1. `/dev/<app>` previews an unpublished draft. Studio allows it only for users with read on `Studio Page`; everyone else gets 403 until the page is published.
2. Supported path: publish the app (see studio-publish-verify), then any signed-in user opens `/<app>`.
3. To preview drafts as a role, add a read-only Custom DocPerm on `Studio Page` for that role. It exposes page definitions, not business data.
4. Guest pages (`guest_access`) cannot hold action buttons, stat counts or a header action.

## Agent can apply
Give the user the steps. A Custom DocPerm is a security change: use role-permissions and confirm first.

## Verify
Open `/dev/<app>` as that role: the page renders and pickers load.

## Pitfalls
- Do not grant Studio User for previews: it can write.
- Data blocks still obey each DocType's own permissions. A user without the role sees empty states, not records.
- Say who can see a page before publishing it.
