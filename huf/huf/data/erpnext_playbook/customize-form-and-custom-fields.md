---
card_id: customize-form-and-custom-fields
title: "Customize Form and Custom Fields"
aliases: ["add field", "custom field", "hide field", "make field mandatory", "change label", "customize doctype"]
route: /app/customize-form
doctypes: [Customize Form, Custom Field, Property Setter]
required_role: System Manager
---
Card: customize-form-and-custom-fields (customize form and custom fields)
## When
User wants to add a field to a standard DocType, or change a label, mandatory/hidden state, or options.

## Steps
1. Open `Customize Form`, set `doc_type`.
2. Add a row in the fields grid, or edit an existing field's label, Mandatory, Hidden, Options, Default.
3. Save; reload the desk.
4. Alternative: create a `Custom Field` directly: `dt`, `label`, `fieldname`, `fieldtype`, `insert_after`, `options`, `reqd`.

## Agent can apply
Create `Custom Field` with write permission after confirming DocType, label and type. Property changes (Property Setter) only on request. Deleting a custom field is irreversible for its data: confirm.

## Verify
Open a new doc of the DocType; the field appears at the right position and saves a value.

## Pitfalls
- Standard fields cannot be deleted or have their type changed.
- Pick `insert_after` explicitly or the field lands at the end.
- `fieldname` is permanent.
