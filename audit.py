import json
import os
import frappe
os.chdir('/home/ubuntu/rts/frappe/benches/libraryhufnative02/sites')
frappe.init(site='libraryhufnative02.localhost')
frappe.connect()
frappe.set_user('Administrator')
names = ('Book', 'Borrower', 'Book Loan', 'Library Loan')
print(json.dumps({
    'custom_doctypes': frappe.db.count('DocType', {'custom': 1}),
    'studio_apps': frappe.db.count('Studio App') if frappe.db.exists('DocType', 'Studio App') else 0,
    'deskai_action_approvals': frappe.db.count('DeskAI Action Approval') if frappe.db.exists('DocType', 'DeskAI Action Approval') else 0,
    'library_doctypes': {name: bool(frappe.db.exists('DocType', name)) for name in names},
}))
frappe.destroy()
