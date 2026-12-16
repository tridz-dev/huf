---
title: "Process Manufacturing"
source_url: "https://docs.frappe.io/erpnext/process-manufacturing"
section: manufacturing
---

# Process Manufacturing

## What is process manufacturing

Process manufacturing makes products from a formula, also called a recipe. Raw materials are mixed, heated, cooked, fermented, spun or dried, and the product cannot be taken apart again. Examples are food and drinks, chemicals, paints, medicines, cosmetics and yarn.

The material goes through a line of machines, one operation after the other. Each operation changes the material, for example into a pre-mix or a cooked base. Some weight is lost in most operations, for example as steam. The last operation fills or packs the finished good.

Discrete manufacturing is different. It assembles countable parts, for example a chair or a phone, and the bill of materials lists the parts of one unit. See [Discrete Manufacturing](https://docs.frappe.io/erpnext/discrete-manufacturing).

In process manufacturing, you plan:

- The formula of one batch, as a quantity or a percentage of each raw material.
- The operations of the line, the machine of each operation and its yield.
- The packing of the finished good.

## Process manufacturing in ERPNext

In ERPNext, you design the line in BOM Creator and run its Work Orders from one screen, the Plant Builder.

### How it works

1. **Design** the process in BOM Creator: the formula, the operations, the machine of each operation and the packing.
2. **Create BOMs** from the design.
3. **Make a Work Order** from the BOM.
4. On the Work Order, click **Open in Plant Builder** and run the Work Order operation by operation. ERPNext makes and completes the Job Cards and the Stock Entries for you.

## Part 1: Design the process in BOM Creator

A process design holds the formula for one batch, the operations, the machine of each operation and the packing. After you submit the design, **Create BOMs** makes the BOM.

### Before you start

Set up these records once. If a record is missing, the design shows what to add.

| Record                                       | What to set                                                                                                                         |
| -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Finished good (Item)                         | **Weight Per Unit** and **Weight UOM**, for example 0.5 Kg for each Nos.                                                            |
| Raw materials and semi-finished goods (Item) | A stock UOM in the weight unit, or **Weight Per Unit**, or a row for the weight unit in **Units of Measure**.                       |
| Semi-finished goods (Item)                   | Only when **Skip Semi-Finished Goods** is off. One item for each operation except the last.                                         |
| Workstation Type                             | A **Machine Model**, for example Mixer, Steam Kettle, Filling Line or Bagging Line. ERPNext adds 15 default types.                  |
| Workstation                                  | One for each machine, with a **Workstation Type** and a **Warehouse**.                                                              |
| Operation                                    | One for each step of the line. To ask for quality readings in an operation, set a **Quality Inspection Template** on the Operation. |

The last operation of every process packs the finished good. It needs a Workstation whose type has the Machine Model **Filling Line** or **Bagging Line**.

### 1. Start the design

1. Go to **Manufacturing &gt; BOM Creator** and click **New**.
2. Set the **Design Name**, the **Finished Good** and the **Company**.
3. Set **Type of Manufacturing** to **Process**.
4. Set the **Finished Good Quantity**. This is the batch size.
5. Set the **Raw Material Warehouse** and the **Formula Tolerance (%)**.

The **Design** tab shows the design on the left and a 3D preview of the line on the right.

![](/files/01-bom-creator-formulabca759.webp)

### 2. Choose whether to stock semi-finished goods

When you select Process, ERPNext turns on **Skip Semi-Finished Goods**. Then only the last operation makes an item, the finished good. Each earlier operation consumes its raw materials, and their cost goes into the finished good.

To stock an item after each operation, turn off **Skip Semi-Finished Goods**. Each operation then makes a semi-finished good, for example a pre-mix or a cooked base. The next operation uses this item.

### 3. Add the operations

1. Click **Add Operation** and select the type of machine.
2. Set the **Operation**, the **Machine** and the **Minutes**.
3. If **Skip Semi-Finished Goods** is off, set the **Semi-finished Good** that the operation makes. The next operation uses this item.
4. Set the **Yield (%)**, the share of the weight that comes out. For example, a kettle that boils off 20% of the water has a yield of 80%.
5. To run two operations at the same time, set **Runs With** on the second operation.
6. End the process with a packing operation on a Filling Line or a Bagging Line, and add its packing materials.

### 4. Add the formula

1. In each operation, click **Add Raw Material** and select the item.
2. Type the **Quantity** for one batch, or type the **%** of the batch weight. When you type a percentage, ERPNext calculates the quantity.
3. Open the row menu (**...**) of one material and click **Use as Balance**. ERPNext calculates its quantity so that the batch makes the weight that you need. Water is a common balance item.

![](/files/02-bom-creator-operations.webp)

### 5. Create the BOMs

While you work, a red box above the operations lists what to fix, for example "2 things to fix before creating BOMs". When the box goes away, the design is complete.

1. Save and submit the BOM Creator.
2. Click **Create BOMs**.

ERPNext makes the BOM of the finished good, with the operations of the design.

## Part 2: Run the Work Order in the Plant Builder

You run the whole Work Order from one screen. Each action on the screen makes and completes the Job Cards and the Stock Entries for you. You do not open a Job Card or a Stock Entry.

### 1. Open the Work Order in the Plant Builder

1. Make a Work Order from the BOM that the design made.
2. On the Work Order, click **Open in Plant Builder**.

![](/files/03-work-order-open-in-plant-builder.webp)

The Plant Builder shows the line in 3D on the left. On the right, it shows the operations of the run and the Stock Entries made so far.

### 2. Start the Work Order

1. In **Plan the Batch**, check the quantity to make. The formula changes with the quantity.
2. Click **Start Work Order**.

![](/files/04-plan-the-batch.webp)

### 3. Run each operation

Each operation has two actions: **Consume Materials** and **Produce**.

1. In **Actual**, type the quantity that you put into the machine. If a material is more than the Formula Tolerance off the formula, or is not in stock, the operation shows the error and you cannot consume.
2. Click **Consume Materials**.

![](/files/05-consume-materials.webp)

3. When the operation is done, click **Record Output**.
4. Type the quantity made. If the operation asks for a quality reading, type it. A reading outside its range stops the output.
5. Click **Produce**.

![](/files/06-record-output.webp)

The next operation then gets the output and becomes ready. Do the same for each operation. The last operation packs the finished good.

To pass only part of the output to the next operation, type a smaller quantity in **Actual**. The rest waits as the next lot of that operation.

### What ERPNext does for each action

| You click                                           | ERPNext does this automatically                                                                                                                                                                                                                                                                                                                                                                                                                 |
| --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Start Work Order**                                | Submits the Work Order. Makes a Job Card for each operation and starts the Job Cards of the first operations.                                                                                                                                                                                                                                                                                                                                   |
| **Consume Materials**                               | Makes and submits a Material Transfer for Manufacture into the warehouse of the machine, against the Job Card of the operation.                                                                                                                                                                                                                                                                                                                 |
| **Produce**                                         | Completes and submits the Job Card with the quantity made and the process loss. Makes and submits the Manufacture entry for the item of the operation. With **Skip Semi-Finished Goods**, it makes a Material Consumption for Manufacture entry instead. Saves the Quality Inspection when the operation asks for readings. Starts the Job Card of the next operation. Makes a Job Card for the next lot when part of the quantity still waits. |
| **Produce** in the last operation                   | Makes the Manufacture entry for the finished good and completes the Work Order with its process loss.                                                                                                                                                                                                                                                                                                                                           |
| **Pause** and **Resume**                            | Pauses and resumes the Job Cards that run.                                                                                                                                                                                                                                                                                                                                                                                                      |
| **Report Machine Breakdown**, then **Stop Machine** | Pauses the Job Card and sets the Workstation status to Problem.                                                                                                                                                                                                                                                                                                                                                                                 |
| **Restart Machine**                                 | Makes a Downtime Entry with the stop reason and resumes the Job Card.                                                                                                                                                                                                                                                                                                                                                                           |
| **Run Another Batch**                               | Makes a new Work Order from the same BOM.                                                                                                                                                                                                                                                                                                                                                                                                       |

### 4. The completed Work Order

When the last operation finishes, the Work Order is completed. The screen shows the good units, the process loss, the overall yield and the batch of each operation.

![](/files/07-run-completed.webp)

The Work Order shows everything the Plant Builder made, in the **Job Cards** tab and the **Stock Entries** tab.

![](/files/08-work-order-job-cards.webp)

![](/files/09-work-order-stock-entries.webp)

### Common messages

| Message                                                | What to do                                                                                             |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------ |
| A material is off the formula                          | Change the actual quantity, or change the Formula Tolerance on the design.                             |
| Only part of a material is in stock                    | Bring the material into the Raw Material Warehouse, or consume less.                                   |
| You cannot make more than the materials that went in   | Type the quantity actually made.                                                                       |
| A machine is busy, or is reserved by capacity planning | Start the operation when the machine is free, or turn off capacity planning in Manufacturing Settings. |
| Resume the Work Order before you consume materials     | Click **Resume** at the top of the screen.                                                             |

## Video

![](/files/process-manufacturing-demob0ac47.mp4)
