---
title: "Workstation Type"
source_url: "https://docs.frappe.io/erpnext/workstation_type"
section: manufacturing
---

# Workstation Type

A Workstation Type is a group of workstations that do the same work. For example, a factory has three laser cutters. You make one Workstation Type, "Laser Cutter", and link the three workstations to it.

A Workstation Type does these things:

- It keeps one operating cost per hour for all its workstations.
- A BOM or a Routing operation can use the Workstation Type instead of one Workstation. The Job Card then gets a workstation of that type that is free.
- In version 17 and later, it tells the Plant Builder which machine to draw. You can also design a 3D model of the machine.

![](/files/01-workstation-type.webp)

## Fields

| Field                     | What it does                                                                                       |
| ------------------------- | -------------------------------------------------------------------------------------------------- |
| Workstation Type          | The name of the group, for example "Laser Cutter".                                                 |
| Operating Components Cost | The costs per hour, one row for each Operating Component, for example electricity or labor.        |
| Net Hour Rate             | The total of the Operating Cost column. ERPNext calculates it when you save.                       |
| Machine Model             | The machine that the Plant Builder draws, for example Mixer or Filling Line. Version 17 and later. |
| Shapes                    | The 3D model of the machine. Version 17 and later.                                                 |
| Description               | A description of the work that the workstations do. It is in the Description tab.                  |

## Create a Workstation Type

1. Go to **Manufacturing &gt; Workstation Type &gt; New**.
2. Enter the **Workstation Type**, for example "Laser Cutter".
3. In **Operating Components Cost**, add a row for each cost:
  1. Select the **Operating Component**, for example "Electricity".
  2. Enter the **Operating Cost** per hour.
4. Save. ERPNext sets the **Net Hour Rate** to the total of the operating costs.

An Operating Component can be in the table only one time.

## Link the workstations

1. Open a **Workstation**.
2. Select the **Workstation Type**.
3. ERPNext copies the operating costs of the type into the **Operating Components Cost** table of the workstation.
4. Save.

![](/files/02-workstation.webp)

You can change the costs of one workstation after you link it. For example, an older laser cutter uses more electricity.

When you change the costs on the Workstation Type, ERPNext updates the workstations that still have the old costs of the type. A workstation that has its own costs keeps them.

## Use it in a BOM or a Routing

In the **Operations** table of a BOM or a Routing, set the **Workstation Type** of the operation and keep **Workstation** empty. Do this when any workstation of the type can do the operation.

![](/files/03-bom-operations.webp)

The **Hour rate** of the operation comes from:

1. The Workstation, when the operation has a Workstation.
2. The Workstation Type, when the operation has no Workstation.

Each operation of a Work Order must have a Workstation or a Workstation Type. If it has neither, you cannot submit the Work Order.

## How a Job Card gets its workstation

A Work Order makes a Job Card for each operation. When the operation has a Workstation Type and no Workstation, ERPNext selects the workstation for the Job Card:

1. It looks at the enabled workstations of the type, the oldest first.
2. It selects the first workstation that has no other job at the planned time.
3. When all the workstations are busy, it moves the planned start of the job to the end of the job that ends first.

When the Workstation Type has no enabled workstation, ERPNext shows the message "Workstation Type ... has no enabled Workstation". Enable or link a workstation, then try again.

## Machine Model

Version 17 and later.

The **Machine Model** tells the Plant Builder which machine to draw for workstations of this type. The Process editor of the BOM Creator and the Plant Builder run show these machines.

| Machine Model | Use                                            |
| ------------- | ---------------------------------------------- |
| Mixer         | Blends raw materials into a batch.             |
| Steam Kettle  | Heats and cooks a batch.                       |
| Reactor       | Runs a reaction under heat in a closed vessel. |
| Fermenter     | Ferments a batch over time.                    |
| Mill          | Grinds solids.                                 |
| Dryer         | Removes moisture from a batch.                 |
| Cooler        | Cools a batch after heating.                   |
| Filling Line  | Packing. Fills, caps and labels bottles.       |
| Bagging Line  | Packing. Fills and seals bags.                 |

When you install ERPNext, it makes a Workstation Type for each Machine Model. It also makes textile examples with their own 3D model: Blow Room Line, Carding Machine, Draw Frame, Speed Frame, Ring Frame and Cone Winder. You can rename them or make more.

In a Process design, **Add Operation** shows the Workstation Types that have a Machine Model or their own 3D model. The operation then lets you select a **Machine**, which is a Workstation of that type.

![](/files/04-process-add-operation.webp)

A Process design must end with one packing operation, on a Filling Line or a Bagging Line. The Plant Builder draws the packing lines itself, so they have no 3D model.

## Add a 3D model

Version 17 and later.

When a Workstation Type has no shapes, the Plant Builder draws the preset of its **Machine Model**. When there is no Machine Model, it draws a plain machine. To draw your own machine, add shapes. For example, a textile mill makes a "Ring Frame" Workstation Type and builds a ring frame from boxes and small tanks.

You can add the shapes in the Machine Designer or in the **Shapes** table of the form. The Machine Designer shows the machine while you change it, so it is easier to use.

### Use the Machine Designer

1. Open the Workstation Type.
2. Click **3D Model &gt; Open Designer**. For a new Workstation Type, save it first, because the button shows only after you save. If the form has other changes, ERPNext saves them before it opens the designer.
3. To start from a preset, click **Copy Preset** and select a machine, for example Mill. To start from nothing, go to step 4.
4. Click **Add Shape** and select the shape.
5. Set the size, the position and the **Finish** of the shape. The preview on the right shows the result.
6. Repeat steps 4 and 5 for each part of the machine.
7. Turn on **Run Machine** to see the machine work: agitators turn, steam rises and parts shake.
8. Click **Save**.

![](/files/05-machine-designer.webp)

Use the icons on a shape card to duplicate or remove a shape. Select a card to show its shape in the preview.

### Use the Shapes table

1. Open the Workstation Type.
2. To start from the preset of the Machine Model, click **3D Model &gt; Copy Preset Shapes**. If the table has rows, ERPNext asks before it replaces them.
3. Add a row to **Shapes** for each part of the machine.
4. Save.

![](/files/06-3d-model-and-shapes.webp)

### Shapes

| Shape      | What it draws                                                                                                         | Size fields          |
| ---------- | --------------------------------------------------------------------------------------------------------------------- | -------------------- |
| Box        | A block, for example a frame, a motor or a control panel.                                                             | Width, Depth, Height |
| Tank       | A closed tank.                                                                                                        | Radius, Height       |
| Open Tank  | A tank with an open top.                                                                                              | Radius, Height       |
| Band       | A ring around a tank. It shows the color of its **Finish** while the machine works. Use the Heat finish for a heater. | Radius, Height       |
| Agitator   | A stirrer that turns while the machine works.                                                                         | Radius               |
| Steam      | A steam plume while the machine works.                                                                                | None                 |
| Bubbles    | Bubbles that rise from the batch level while the machine works.                                                       | Height               |
| Fizz       | Fizz in the batch while the machine works.                                                                            | Radius, Height       |
| Flow Strip | A flat strip that moves while the machine works, for example a conveyor or a sliver.                                  | Width, Depth         |

Each size must be greater than zero.

### Position

Positions are measured from the center of the machine. In the Machine Designer, the center is where the two gray lines cross. One grid square is 20.

| Field | Meaning                                                |
| ----- | ------------------------------------------------------ |
| X     | The distance from the center, from left to right.      |
| Y     | The distance from the center, from back to front.      |
| Z     | The height of the bottom of the shape above the floor. |

To put a shape on top of another shape, set its **Z** to the height of the lower shape. For example, a motor on top of a box that is 44 high has a Z of 44.

### Finish and options

| Field               | What it does                                                                                                                                                                                              |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Finish              | The color or material: Steel, Dark, Plate, a color, Product or Heat. Product takes the color of the batch. Heat flashes red and amber while the machine works. Agitator, Bubbles and Fizz have no finish. |
| Show Batch Level    | Tank and Open Tank only. Fills the tank up to the batch level.                                                                                                                                            |
| Small               | Steam only. Draws a small plume.                                                                                                                                                                          |
| Shake While Working | Shakes the shape while the machine works. Use it for parts that vibrate, for example a motor.                                                                                                             |

## Video

![](/files/workstation-type-3d-designer-demo.mp4)

## Related pages

- [Workstation](https://docs.frappe.io/erpnext/user/manual/en/workstation)
- [Bill of Materials](https://docs.frappe.io/erpnext/user/manual/en/bill-of-materials)
- [Routing](https://docs.frappe.io/erpnext/user/manual/en/routing)
- [Process Manufacturing](https://docs.frappe.io/erpnext/process-manufacturing)
