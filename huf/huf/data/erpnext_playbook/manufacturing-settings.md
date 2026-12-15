---
card_id: manufacturing-settings
title: "Manufacturing Settings"
aliases: ["production settings", "overproduction", "backflush", "job cards", "capacity planning", "work order defaults"]
route: /app/manufacturing-settings
doctypes: [Manufacturing Settings]
required_role: Manufacturing Manager / System Manager
---
Card: manufacturing-settings (manufacturing settings)
## When
User wants to tune how work orders, job cards, capacity and material consumption behave.

## Steps
1. Open `Manufacturing Settings`.
2. `enable_operations_and_job_cards` for routing workflows.
3. `backflush_raw_materials_based_on` (`BOM` or `Material Transferred for Manufacture`).
4. `overproduction_percentage_for_work_order`, `overproduction_percentage_for_sales_order`.
5. `disable_capacity_planning`, `capacity_planning_for_days`, `mins_between_operations`.
6. `update_bom_costs_automatically`, `material_consumption`, `allow_production_on_holidays`.

## Agent can apply
Update individual fields with write permission after confirmation (affects all new work orders).

## Verify
Create a draft Work Order and confirm it follows the chosen consumption and capacity behavior.

## Pitfalls
- Existing work orders keep earlier behavior.
- Changing backflush basis changes stock consumed.
- Capacity planning can block scheduling if workstations lack working hours.
