import os
import sys
from pathlib import Path

secrets_dir = Path(os.environ['USE_LLM_SECRETS_DIR'])
for secret_file in secrets_dir.glob('*.env'):
    for line in secret_file.read_text().splitlines():
        if line and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            os.environ.setdefault(key, value.strip().strip('\"').strip("'"))

bench = Path('/home/ubuntu/rts/frappe/benches/renewal')
sys.path.insert(0, str(bench / 'apps'))
os.chdir(bench)
import frappe
from frappe.utils.password import update_password

frappe.init(site='renewal.localhost', sites_path=str(bench / 'sites'))
frappe.connect()
update_password('Administrator', os.environ['RENEWAL_ADMIN_TEMP'])
if 'GEMINI_API_KEY' in os.environ:
    if frappe.db.exists('AI Provider', 'Google'):
        provider = frappe.get_doc('AI Provider', 'Google')
    else:
        provider = frappe.get_doc({'doctype': 'AI Provider', 'provider_name': 'Google', 'provider_brand': 'google'})
    provider.api_key = os.environ['GEMINI_API_KEY']
    provider.save(ignore_permissions=True)
    if frappe.db.exists('AI Model', 'gemini-4-carbon'):
        model = frappe.get_doc('AI Model', 'gemini-4-carbon')
    else:
        model = frappe.get_doc({'doctype': 'AI Model', 'model_name': 'gemini-4-carbon', 'provider': 'Google', 'modalities': 'Text'})
    model.save(ignore_permissions=True)
frappe.db.commit()
print('admin password reset; provider=Google configured' if 'GEMINI_API_KEY' in os.environ else 'admin password reset')
frappe.destroy()
