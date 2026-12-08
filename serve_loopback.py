"""Serve this isolated trial site and its built assets on loopback."""
from __future__ import annotations

import os

BENCH = "/home/ubuntu/rts/frappe/benches/libraryhufadmin01"
SITE = "libraryhufadmin01.localhost"
PORT = 8211

os.chdir(f"{BENCH}/sites")

import werkzeug.serving

run_simple = werkzeug.serving.run_simple


def bind_loopback(hostname: str, port: int, *args, **kwargs):
    if int(port) != PORT:
        raise RuntimeError("unexpected WSGI port")
    return run_simple("127.0.0.1", port, *args, **kwargs)


werkzeug.serving.run_simple = bind_loopback

from frappe.app import serve

serve(port=PORT, site=SITE, sites_path=".", no_reload=True)
