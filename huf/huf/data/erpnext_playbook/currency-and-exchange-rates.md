---
card_id: currency-and-exchange-rates
title: "Currency and Exchange Rates"
aliases: ["enable currency", "add exchange rate", "currency conversion", "multi currency", "foreign currency"]
route: /app/currency-exchange
doctypes: [Currency, Currency Exchange]
required_role: System Manager (Currency); Accounts Manager (rates)
---
Card: currency-and-exchange-rates (currency and exchange rates)
## When
User transacts in a foreign currency or wants to add or enable a currency or rate.

## Steps
1. Open `Currency`, find the code (e.g. USD), tick `enabled`. Review `symbol`, `fraction`, `fraction_units`, `smallest_currency_fraction_value`, `number_format`.
2. Open `Currency Exchange`, New: `date`, `from_currency`, `to_currency`, `exchange_rate`.
3. Tick `for_buying` / `for_selling` as applicable.
4. For party-currency accounts, set `account_currency` on the Account (see chart-of-accounts).

## Agent can apply
Update `Currency.enabled` and create `Currency Exchange` rows with write permission. UI only: automatic rate fetch configuration.

## Verify
Create a draft invoice in the foreign currency; the exchange rate is fetched for its date.

## Pitfalls
- Rate direction is from_currency to to_currency; enter the right way round.
- Without a rate for the date the document asks the user to enter one.
- Changing a company's base currency after transactions is not supported.
