---
card_id: item-price-and-price-lists
title: "Item Price and Price Lists"
aliases: ["set price", "price list", "selling price", "buying price", "standard rate", "item rate"]
route: /app/item-price
doctypes: [Item Price, Price List]
required_role: Sales Master Manager / Purchase Master Manager
---
Card: item-price-and-price-lists (item price and price lists)
## When
User wants to set a price for an item or create a selling or buying price list.

## Steps
1. Create `Price List`: `price_list_name`, `currency`, `selling` and/or `buying`, `enabled`.
2. Create `Item Price`: `item_code`, `price_list`, `price_list_rate`, `uom`.
3. Optional `valid_from`, `valid_upto`, `customer` or `supplier`, `batch_no`.
4. Set the default list in Selling Settings (`selling_price_list`) / Buying Settings (`buying_price_list`).

## Agent can apply
Create `Price List` and `Item Price` with write permission. Bulk prices from a list the user provides are fine; confirm count first.

## Verify
Create a draft Sales Order with the item and customer: rate equals `price_list_rate`.

## Pitfalls
- A price list is for selling or buying; flag matters when picking.
- Price list `currency` must match the transaction or be converted.
- Pricing rules can override the rate (see pricing-rules-and-discounts).
