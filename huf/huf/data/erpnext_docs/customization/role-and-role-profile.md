---
title: "Role and Role Profile"
source_url: "https://docs.frappe.io/erpnext/role-and-role-profile"
section: customization
---

# Role and Role Profile\n

**A Role defines the permissions for accessing various documents in ERPNext.**

Roles define a set of permissions which can be set from the Roles Permission Manager. Most commonly used roles are already defined in ERPNext, you can use the system with them. If needed, you can add more roles. For example, if you assign the Sales User role to a user, they'll be able to access documents like Quotations and Sales Orders since the permissions are already set for the role Sales User.

**Role profiles store different roles so that multiple roles can be assigned at once.**

Role Profiles act as a template to store and select multiple roles. This Role Profile can then be assigned to a User. For example, a Sales Supervisor will have the roles Employee, Sales Manager, Sales User, and Sales Master Manager. Role Profiles are useful to assign multiple roles at once when adding multiple employees.

To access Role, go to:

> Home > Users and Permissions > Role

## 1. How to add a Role

1. Go to the Role list, click on New.
2. Enter a name for the Role.
3. Choose whether the Role has desk access. A role that has desk access can access ERPNext modules and the company's documents. The level of access depends on the roles assigned to the user.
4. Save.

You can add two factor authentication for the role and also restrict it to a specific domain. From here, you can go to the Roles Permission Manager and set permissions for the role across different DocTypes.

![Permissions for new Role](/files/role-permissions.png)

## 2. How to add a Role Profile

To access Role Profile, go to:

> Home > Users and Permissions > Permissions > Role Profile

1. Go to the Role Profile list, click on New.
2. Enter a name.
3. Select the roles you want to assign to this profile.
4. Save Role Profile
