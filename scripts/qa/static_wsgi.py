"""WSGI entry for benches started with gunicorn (fbench / rts bench up).

`frappe.app:application` serves /assets and /files only when it is started by `bench serve`
(werkzeug dev server). Under gunicorn both return 404, so the Huf SPA (/assets/huf/frontend/...)
never loads. This module wraps the same application with Frappe's own static middleware:

    env/bin/gunicorn --chdir sites -b 127.0.0.1:PORT -w 2 -t 120 --reload static_wsgi:application

Copy it into `<bench>/sites/` (gunicorn runs with --chdir sites). QA/dev use only: in production
nginx serves these paths.
"""

import frappe.app as _frappe_app

_frappe_app.application_with_statics()
application = _frappe_app.application
