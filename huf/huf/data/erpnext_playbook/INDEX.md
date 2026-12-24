# ERPNext Setup Playbook Index

card_id | title | scope
--- | --- | ---
company-setup | Company Setup | User wants to create a company or set its default accounts, currency, warehouse or cost center.
fiscal-year | Fiscal Year | Posting fails with 'date not in any Fiscal Year', or a new accounting year must be opened.
chart-of-accounts | Chart of Accounts | User wants to add or restructure ledger accounts, or an account type is missing for a default.
currency-and-exchange-rates | Currency and Exchange Rates | User transacts in a foreign currency or wants to add or enable a currency or rate.
currency-and-float-precision | Currency and Float Precision | Amounts, rates or quantities show or round to the wrong number of decimals.
naming-series | Naming Series | User wants a different prefix, a new series, a required series choice, or to reset/continue a counter.
users-and-roles | Users and Roles | User wants to add a person, grant a role, or disable an account.
role-permissions | Role Permissions | User wants a role to read/write/create/submit/cancel a DocType, or asks why a user lacks access.
user-permissions | User Permissions | User wants to restrict a user to specific records (company, warehouse, territory, cost center).
customize-form-and-custom-fields | Customize Form and Custom Fields | User wants to add a field to a standard DocType, or change a label, mandatory/hidden state, or options.
frappe-studio | Frappe Studio | User wants to build custom pages or apps visually on top of Frappe data instead of writing frontend code.
item-setup | Item Setup | User wants to create or edit a sellable, purchasable or stocked product or service.
item-price-and-price-lists | Item Price and Price Lists | User wants to set a price for an item or create a selling or buying price list.
pricing-rules-and-discounts | Pricing Rules and Discounts | User wants an automatic discount, margin or free-item rule on items, groups or customers.
uom-and-conversion | UOM and Conversion | User wants a new unit, or an item sold or bought in a different unit than it is stocked.
warehouses | Warehouses | User wants to create a stock location or organise warehouses.
stock-settings-and-valuation | Stock Settings and Valuation | User wants to choose valuation method, allow negative stock, freeze stock, or set stock defaults.
opening-stock | Opening Stock | User is going live and needs to load existing stock quantities and values.
taxes-and-tax-templates | Taxes and Tax Templates | User wants taxes added automatically on sales or purchase documents.
accounts-settings | Accounts Settings | User wants to change site-wide accounting behavior.
payment-terms | Payment Terms | User wants invoices to get due dates or split payments (net 30, 50 percent advance).
mode-of-payment | Mode of Payment | User wants payment methods (cash, bank transfer) with the right default ledger account.
opening-balances | Opening Balances | User is going live and needs to load account balances and outstanding invoices.
bom | Bill of Materials | User wants to define what raw materials (and operations) make a finished item.
workstation-and-operations | Workstations and Operations | User wants to model machines and the steps they perform for production costing and scheduling.
manufacturing-settings | Manufacturing Settings | User wants to tune how work orders, job cards, capacity and material consumption behave.
work-order-flow | Work Order Flow | User wants to produce finished goods from a BOM and move stock accordingly.
selling-settings | Selling Settings | User wants to change defaults and rules for the selling cycle.
buying-settings | Buying Settings | User wants to change defaults and rules for the purchasing cycle.
print-and-letterhead | Print Formats and Letterhead | User wants their logo/header on prints or a customized print layout.
email-account | Email Account | User wants to send or receive email from the site.
system-settings | System Settings | User wants site-wide language, time zone, formats, security or login behavior changed.
studio-overview | Studio Overview for DeskAI | User wants a custom page or app (portal, work queue, board, dashboard) and you must decide how DeskAI builds it in Studio.
studio-archetypes | Studio Page Archetypes | User wants a new Studio page for an existing DocType and you must pick the page type and fill its parameters.
studio-block-catalog | Studio Block Catalog | User asks which building blocks a Huf-authored Studio page can contain, or an edit needs a block kind for `insert`.
studio-data-binding | Studio Data Binding | User wants a Studio page to show, filter or search records of a DocType, or asks why a table is empty.
studio-edit-customized-page | Edit a Customized Studio Page | User wants a small change to an existing Studio page: a label, a style, a filter, remove or add a block.
studio-publish-verify | Publish and Verify a Studio Page | User explicitly asks to publish a Studio page, or to undo a publish.
studio-permissions-preview | Studio Permissions and Preview | A role user cannot open `/dev/<app>`, or the user asks who can see a Studio page.
studio-errors-fixes | Studio Authoring Errors and Fixes | A Studio propose tool or draft save was rejected and the call must be fixed in one retry.
studio-theme-and-design | Studio Theme and Design Rules | User asks how a Studio page should look, or a style edit was rejected.
builder-overview | Builder Overview for DeskAI | User wants a public website page and you must decide how DeskAI builds it.
builder-archetypes | Builder Page Archetypes | User wants a new website page and you must pick its type and fill the spec.
builder-section-catalog | Builder Section Catalog | You fill the content or sections of a website page, or insert or replace a section with a patch.
builder-data-binding | Builder Data and Public Records | A website page must show records of a DocType, or a list on a page is empty.
builder-design | Builder Design Rules | User asks how a website page should look, or quality findings mention design.
builder-edit-existing-page | Edit an Existing Builder Page | User wants a change to a website page that exists: a text, a link, a style, a section.
builder-publish-verify | Publish and Verify a Builder Page | User explicitly asks to publish a website page, or asks who can see it.
builder-errors-fixes | Builder Authoring Errors and Fixes | A Builder propose tool was rejected and the call must be fixed in one retry.
