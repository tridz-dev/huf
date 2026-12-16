---
card_id: company-setup
title: "Company Setup"
aliases: ["create company", "add company", "company defaults", "company abbreviation", "multi company"]
route: /app/company
doctypes: [Company]
required_role: System Manager (Accounts Manager can edit)
---
Card: company-setup (company setup)
## When
User wants to create a company or set its default accounts, currency, warehouse or cost center.

## Steps
1. Open `Company` and click New.
2. Set `company_name`, `abbr` (unique, used in account/warehouse names), `default_currency`, `country`.
3. Choose `create_chart_of_accounts_based_on` (`Standard Template` then `chart_of_accounts`, or `Existing Company` then `existing_company`).
4. Save. Standard accounts, cost center and warehouses are generated.
5. Set defaults on the saved company: `default_receivable_account`, `default_payable_account`, `default_income_account`, `default_expense_account`, `default_bank_account`, `default_cash_account`, `cost_center`, `default_warehouse`, `default_letter_head`, `default_holiday_list`.
6. For group structures set `is_group` and `parent_company` (child company).

## Agent can apply
Create/update `Company` fields above with write permission. Confirm first: `default_currency` and `chart_of_accounts` cannot be changed safely once transactions exist. UI only: reviewing the generated chart.

## Verify
Open the saved Company: Chart of Accounts tree exists for it, and the default account fields are filled.

## Pitfalls
- `abbr` and `default_currency` are effectively permanent after first transaction.
- Set `enable_perpetual_inventory` and its stock accounts before the first stock entry (see stock-settings-and-valuation).
- Defaults must be accounts of the same company.
