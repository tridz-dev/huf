---
title: "Discrete Manufacturing"
source_url: "https://docs.frappe.io/erpnext/discrete-manufacturing"
section: manufacturing
---

# Discrete Manufacturing

## What is discrete manufacturing

Discrete manufacturing assembles countable parts into a product. You can count each unit, and you can take it apart again. Examples are furniture, machines, vehicles, electronics and tools.

The bill of materials lists the parts of one unit. A part can be a sub-assembly with its own parts, for example the frame of a workbench. Each sub-assembly gets its own BOM.

Process manufacturing is different. It makes products from a formula, and the product cannot be taken apart again. See [Process Manufacturing](https://docs.frappe.io/erpnext/process-manufacturing).

In discrete manufacturing, you plan:

- The parts of the product and the quantity of each part.
- The sub-assemblies, and the parts of each sub-assembly.
- Optionally, the operations of each assembly and the parts that each operation uses.

## Discrete manufacturing in ERPNext

In ERPNext, you design the product in BOM Creator. **Create BOMs** then makes one BOM for the finished good and one BOM for each sub-assembly.

A Discrete design works in one of two ways:

|             | Without operations                                                             | With operations                                                                                 |
| ----------- | ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------- |
| Use it when | You assemble the parts and do not track the work steps.                        | You track each work step on a Job Card, for example cutting, welding and painting.              |
| Design      | A part tree, by hand or from a design file. A 3D model shows next to the tree. | An operation editor for each assembly. You move each part into the operation that uses it.      |
| BOM         | Parts only.                                                                    | Parts and operations. An operation can make a semi-finished good, or a subcontractor can do it. |
| Work Order  | Material transfer and Manufacture entry.                                       | Job Cards for each operation.                                                                   |

### How it works

1. **Design** the product in BOM Creator: the parts, the sub-assemblies and, optionally, the operations.
2. **Create BOMs** from the design.
3. **Make Work Orders** from the BOMs, or from a Production Plan.
4. **Complete** the Work Orders. With operations, you complete a Job Card for each operation.

## Before you start

Set up these records once.

| Record                                                 | What to set                                                                                                                                                |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Finished good, sub-assemblies and raw materials (Item) | One item for each part. You can also make the items after you submit the design. See [Map the parts to items](#5-map-the-parts-to-items).                  |
| Semi-finished goods (Item)                             | With operations only. One stock item for each operation that makes an item, except the last operation. The last operation makes the item of the assembly.  |
| Operation                                              | With operations only. One for each work step, for example Laser Cutting or Welding.                                                                        |
| Workstation Type and Workstation                       | With operations only. A Workstation Type for each operation, and at least one Workstation of that type. The Job Card of the operation needs a Workstation. |
| Service Item (Item)                                    | For subcontracted operations only. A non-stock item that the subcontractor bills, for example Powder Coating Service.                                      |
| Supplier                                               | For subcontracted operations only. The subcontractor, and a warehouse that holds the materials you send to the subcontractor.                              |

On the semi-finished good of a subcontracted operation, turn on **Is Subcontracted Item**.

## Part 1: Design the product in BOM Creator

### 1. Start the design

1. Go to **Manufacturing &gt; BOM Creator** and click **New**.
2. Set the **Design Name**, the **Finished Good** and the **Company**.
3. Set **Type of Manufacturing** to **Discrete**.
4. To plan operations, turn on **With Operations**. Otherwise, leave it off.

### 2. Add the parts without operations

You can add the parts by hand, or get them from a design file.

To get the parts from a design file:

1. In **Design File**, attach a STEP file (.step or .stp) or a CSV file.
2. Save the design.

ERPNext reads the parts and sub-assemblies from the file. The 3D model shows next to the part tree. A CSV file needs these columns:

- A **Level** or **Item Number** column.
- A **Part Number** or **Part Name** column.
- A **Quantity** column.

![](/files/01-design-file-parts.webp)

To add a part by hand:

1. Below the parts, click **Add raw material**.
2. Select the item and type the **Quantity**.

To add the parts of a sub-assembly:

1. Click the arrow next to the sub-assembly, or open the row menu (**...**) and click **Add Materials**.
2. Add its parts in the same way.

The row menu (**...**) of a part has these actions:

| Action                                 | What it does                                                                                                   |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| **Get Items from BOM**                 | Copies the parts of an existing BOM of the item into the design.                                               |
| **Include Existing BOM**               | Uses an existing BOM of the item for this sub-assembly. The design does not make a new BOM for it.             |
| **Remove from BOM**                    | Keeps a part from the design file in the tree, but leaves it out of the BOMs. **Add Back to BOM** undoes this. |
| **Place in Model** or **Add 3D Model** | Shows a part that you added by hand in the 3D model.                                                           |

### 3. Add the operations

This step applies only when **With Operations** is on.

The Design tab opens on the operations of the finished good. Each sub-assembly row shows how many operations it has.

![](/files/02-operations-of-finished-good.webp)

To add an operation:

1. Click **Add Operation**.
2. Set the **Operation**, the **Workstation Type** and the **Minutes**.
3. If the operation is not the last one, set the **Semi-finished Good** that it makes. The next operation uses this item.
4. To change the order, click **Move Up** or **Move Down** on the operation.

To plan the operations of a sub-assembly:

1. On the sub-assembly row, click the operation count. If it has no operations yet, open the row menu (**...**) and click **Add Operations**.
2. Add its operations in the same way.
3. To go back, click the name of the finished good at the top.

![](/files/03-operations-of-sub-assembly.webp)

#### 3.1 Add Routing

Users can add routing for finished items or semi-finished items by clicking on Add Routing option from the menu.

![](/files/3-row-menu.webp)

### 4. Move the parts into the operations

Each part belongs to one operation. That operation uses the part as a raw material.

1. Open the row menu (**...**) of the part.
2. Under **Move to Operation**, click the operation.

An operation without parts uses only the semi-finished good of the operation before it. For example, the Welding operation welds the Cut Frame Kit and needs no other parts.

### Skip Semi-Finished Goods

Turn on **Skip Semi-Finished Goods** when you do not want to stock an item after each operation. Then:

- Only the last operation makes an item, the item of the assembly.
- The other operations consume their parts. Their cost goes into the item of the last operation.
- Only the last operation can be subcontracted.

### Subcontract an operation

A subcontractor can do an operation for you, for example powder coating.

1. On the operation, turn on **Subcontracted**.
2. Set the **Service Item** that the subcontractor bills.

The operation then gets its own BOM for its semi-finished good, and a Subcontracting BOM.

![](/files/04-subcontracted-operation.webp)

### 5. Map the parts to items

Each part needs an item before you create the BOMs. If you set the item of each part while you add it, skip this step.

1. Save and submit the BOM Creator.
2. Click **Map Items &gt; Suggest Items** to find existing items for the parts.
3. Click **Map Items &gt; Create Missing Items** to make items for the rest. The new items go into the **Item Group for New Items**.

### 6. Create the BOMs

1. Save and submit the BOM Creator, if you did not do this yet.
2. Click **Create BOMs**.

If something is missing, a **Fix These Before Creating BOMs** message lists it. Fix each item and click **Create BOMs** again.

ERPNext makes:

- One BOM for the finished good and one BOM for each sub-assembly.
- With operations, the operations of each BOM.
- For each subcontracted operation, a BOM for its semi-finished good and a Subcontracting BOM.

The footer of the design shows how many BOMs it makes.

![](/files/05-bom-operations.webp)

### How ERPNext sets up the BOMs

| Design                                                                                           | Transfer material against | Backflush                                                            |
| ------------------------------------------------------------------------------------------------ | ------------------------- | -------------------------------------------------------------------- |
| Without operations                                                                               | Work Order                | From **Backflush Raw Materials Based On** in Manufacturing Settings. |
| With operations, no semi-finished goods and no subcontracted operation                           | Work Order                | From Manufacturing Settings.                                         |
| With operations, with semi-finished goods, Skip Semi-Finished Goods or a subcontracted operation | Job Card                  | From Manufacturing Settings.                                         |

Discrete designs never force a backflush method. Your Manufacturing Settings apply.

## Part 2: Make and complete the Work Orders

Each BOM needs its own Work Order. Make the Work Orders of the sub-assemblies first, because the finished good uses their output.

To make all the Work Orders at once, make a Production Plan for the finished good. Click **Get Sub Assembly Items** before you submit it. The Production Plan then makes a Work Order for each level.

### Without operations

1. Submit the Work Order.
2. Click **Start** to transfer the raw materials to the Work-in-Progress Warehouse.
3. Click **Finish** to make the Manufacture entry.

### With operations

When you submit the Work Order, ERPNext makes a Job Card for each operation.

![](/files/06-work-order-job-cards.webp)

When the BOM transfers material against the Work Order:

1. Click **Start** on the Work Order to transfer the raw materials.
2. On each Job Card, set the **Workstation**, then click **Start Job** and **Complete Job**.
3. Submit each Job Card.
4. Click **Finish** on the Work Order to make the Manufacture entry.

When the BOM transfers material against the Job Card, you complete each operation on its Job Card:

1. Open the Job Card of the first operation and set the **Workstation**.
2. Click **Create &gt; Material Transfer** to transfer the parts of this operation.
3. Click **Start Job**. When the work is done, click **Complete Job** and type the quantity made.
4. Submit the Job Card.
5. Click **Record Output** and then **Save and Submit**.
6. Do the same for each next operation.

The Job Card of the last operation makes the item of the Work Order and completes the Work Order.

With **Skip Semi-Finished Goods**, the button in step 5 is **Consume Materials** for all operations except the last.

### Subcontracted operations

You do not start or complete the Job Card of a subcontracted operation. The Subcontracting Receipt completes it.

1. Open the Job Card of the subcontracted operation, set the **Workstation** and submit it.
2. Click **Make Subcontracting PO**.
3. On the Purchase Order, set the **Supplier**, the **Supplier Warehouse** and the rate of the service. Submit it.
4. Click **Create &gt; Subcontracting Order** and submit it.
5. On the Subcontracting Order, click **Transfer &gt; Material to Supplier** and submit the Stock Entry.
6. When the subcontractor returns the item, click **Create &gt; Subcontracting Receipt** and submit it.

The Subcontracting Receipt completes the Job Card. The operation on the Work Order shows as Completed, and the next operation can start. The service cost goes into the value of the semi-finished good.

### What ERPNext does for each action

| You click                                       | ERPNext does this                                                                                                       |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| **Submit** on the Work Order                    | Makes a Job Card for each operation of the BOM.                                                                         |
| **Create &gt; Material Transfer** on a Job Card | Makes a Material Transfer for Manufacture of the parts of this operation, against the Job Card.                         |
| **Record Output**                               | Makes and submits the Manufacture entry for the semi-finished good of the operation. The next Job Card can then use it. |
| **Record Output** on the last Job Card          | Makes the Manufacture entry for the item of the Work Order and completes the Work Order.                                |
| **Consume Materials**                           | Makes the Stock Entry that consumes the parts of the operation. Their cost goes into the item of the last operation.    |
| **Make Subcontracting PO**                      | Makes a Purchase Order for the Service Item, linked to the Job Card.                                                    |
| Submit the **Subcontracting Receipt**           | Puts the semi-finished good into stock, completes the Job Card and the Work Order operation.                            |

### Common messages

| Message                                      | What to do                                                                                                    |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Set the Workstation Type                     | Set the **Workstation Type** of the operation.                                                                |
| Set the operation time                       | Type the **Minutes** of the operation.                                                                        |
| Choose the item this operation makes         | Set the **Semi-finished Good** of the operation.                                                              |
| Add the raw materials it uses                | Move at least one part into the operation, or add an operation before it that makes a semi-finished good.     |
| Set the Service Item the subcontractor bills | Set the **Service Item** of the subcontracted operation.                                                      |
| Service Item must be a non-stock item        | Turn off **Maintain Stock** on the Service Item, or select another item.                                      |
| Tick Is Subcontracted Item on item           | Turn on **Is Subcontracted Item** on the semi-finished good of the subcontracted operation.                   |
| Only the last operation can be subcontracted | With **Skip Semi-Finished Goods**, subcontract only the last operation, or turn off Skip Semi-Finished Goods. |
| Map an item to these parts                   | Set the item of each part, or click **Map Items &gt; Create Missing Items**.                                  |

## Video

![](/files/discrete-manufacturing-with-operations-demo.mp4)
