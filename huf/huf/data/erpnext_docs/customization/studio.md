---
title: "Frappe Studio"
source_url: "https://github.com/frappe/frappe"
section: customization
---

# Frappe Studio

Frappe Studio is the visual app builder of the Frappe Framework. It ships inside the framework (`frappe/frappe`), so there is nothing extra to install: the standalone `frappe/studio` repository was archived in November 2026. A site whose Frappe version does not include Studio has no `/studio` route. No docs.frappe.io page exists for Studio; this page is a summary of its source.

## Routes

- `/studio`: the editor.
- `/dev/<app>`: preview of the current drafts. Needs read access to Studio Page.
- `/<app>`: the published app.

## What an app is made of

- **Studio App**: title, route and home page. It groups the pages.
- **Studio Page**: a tree of blocks, saved as a draft first and copied to the live page on publish. Page titles cannot contain slashes, and two pages of one app cannot have titles that differ only in case, spaces or hyphens.
- **Data sources**: Document List, Document and API Resource rows on a page. They read with the viewer's own permissions.
- **Page script**: optional JavaScript module. Its default export works like a Vue component's `setup()` and returns what the page uses. It is not a `<script setup>` block.
- **Studio Component**: a reusable group of blocks with its own inputs and script.
- **App source files**: shared scripts and styles. Routing code lives in the app's `router.js` file.

Components come from Frappe UI. Styles take different values for desktop, tablet and phone.

## Custom and standard apps

| | Custom app | Standard app |
| --- | --- | --- |
| Stored in | The site database | Files in `<frappe_app>/studio/<studio_app>/` |
| Edited | In Studio, on any site | In developer mode only, in Studio or in the files |
| Languages | JavaScript, JSON, CSS | Also TypeScript and Vue files |

Exporting a custom app turns it into a standard app.

## Bench commands

```bash
bench --site <site> build-studio-app <app-name>   # build one app for production
bench --site <site> watch-studio                  # import app, page and component JSON edited on disk
```

`watch-studio` does not sync deletions: delete the matching record on the site as well.

## Coding agents

The framework repository has a skill for building Studio apps in `skills/studio-app-building`. It covers block trees, data bindings, page scripts, routing and design.
