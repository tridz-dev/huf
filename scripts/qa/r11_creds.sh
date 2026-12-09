#!/bin/bash
# Runs ON the remote. Usage: r11_creds.sh PW KEY SECRET  -> sets those on Administrator of the disposable QA site r11f.
export FBENCH_ROOT=$HOME/rts/frappe PATH=$HOME/rts/bin:$PATH
export QPW=$1 QKEY=$2 QSEC=$3
B=$HOME/rts/frappe/benches/r11f; cd $B || exit 2
cat > /tmp/r11_creds.py <<'PY'
import os
from frappe.utils.password import update_password
update_password("Administrator", os.environ["QPW"])
u = frappe.get_doc("User", "Administrator")
u.api_key = os.environ["QKEY"]; u.api_secret = os.environ["QSEC"]; u.save(ignore_permissions=True)
frappe.db.commit()
print("creds set")
PY
bench --site r11f.localhost console < /tmp/r11_creds.py 2>&1 | rg 'creds set|Error' | head -3
