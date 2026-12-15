---
card_id: workstation-and-operations
title: "Workstations and Operations"
aliases: ["machine", "work center", "production line", "operation", "routing", "hour rate"]
route: /app/workstation
doctypes: [Workstation, Operation, Workstation Working Hour]
required_role: Manufacturing Manager
---
Card: workstation-and-operations (workstation and operations)
## When
User wants to model machines and the steps they perform for production costing and scheduling.

## Steps
1. Create `Workstation`: `workstation_name`, `hour_rate`, `production_capacity`, `holiday_list`, `status`.
2. Add `working_hours` rows (`start_time`, `end_time`, `enabled`).
3. Create `Operation` (`/app/operation`): name, `workstation`, `description`.
4. Reference them from BOM `operations` rows.

## Agent can apply
Create `Workstation` and `Operation` with write permission.

## Verify
Create a BOM with operations: operating cost = `time_in_mins` x `hour_rate`.

## Pitfalls
- Working hours bound scheduling; missing rows cause capacity errors.
- `production_capacity` of 1 serializes jobs.
- Disable (`disabled`) rather than delete in-use workstations.
