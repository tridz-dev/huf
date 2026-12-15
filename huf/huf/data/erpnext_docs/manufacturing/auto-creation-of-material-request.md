---
title: "Auto Creation of Material Request"
source_url: "https://docs.frappe.io/erpnext/auto-creation-of-material-request"
section: manufacturing
---

# Auto Creation of Material Request

**To prevent stockouts, you can track the re-order level of Items. When the stock level goes below the re-order level, a Material Request is created automatically, so that the purchase process can be initiated for the Item.**

## 1. Set the re-order level in the Item

In ERPNext, you can set the re-order level and re-order quantity of an Item in the **Auto re-order** section of the Item's **Inventory** tab. Since the same Item can have a different re-order level in each Warehouse, the re-order levels are set warehouse-wise. For variants, the re-order levels of the template also apply, unless they are overridden.

For each row in the table, set:

- **Request for**: The Warehouse for which the Material Request is raised.
- **Check Availability in Warehouse**: Optionally, a group Warehouse whose projected quantity is compared with the re-order level.
- **Re-order Level**: The stock level at which the Material Request is raised.
- **Re-order Qty**: The quantity to be requested.
- **Material Request Type**: The next action, i.e. Purchase, Transfer, Material Issue or Manufacture. The purpose of the Material Request is set accordingly.

![Re-order level](/files/item-reorder-2026.webp)

## 2. Enable auto creation of Material Requests

To create Material Requests automatically when an Item's stock reaches the re-order level, enable **Raise Material Request when stock reaches re-order level** in the **Stock Planning** tab of [Stock Settings](/erpnext/stock-settings).

Enable **Notify by email on creation of automatic Material Request** if users with the Purchase Manager role should receive an email about these Material Requests.

![Auto Material Request settings](/files/stock-settings-auto-mr-2026.webp)

A separate Material Request is created for each Material Request Type and Company.

If the auto creation of a Material Request fails, users with the Purchase Manager role are informed about the error message. One of the most common error messages is:

**An error occurred for certain Items while creating Material Requests based on Re-order level.** **Date 01-04-2016 not in any Fiscal Year.**

The Fiscal Year could be one of the reasons for the error. Click [here](/erpnext/fiscal-year-error) to learn more about it.

> Note: The system creates a Material Request by comparing the projected quantity of the group Warehouse (Check Availability in Warehouse) with the re-order level. If the group Warehouse is not set, the system compares the projected quantity of the 'Request for' Warehouse with the re-order level. If the projected quantity is more than the re-order level, the Item is not added to the Material Request.

## 3. Related Topics

1. [Material Request](/erpnext/material-request)
2. [Item](/erpnext/item)
3. [Stock Settings](/erpnext/stock-settings)
