"""``frappe`` as seen by ``huf.ai.gateway_service``.

Code moved out of gateway_service keeps resolving ``frappe`` through that module at call time, so anything
that replaces ``gateway_service.frappe`` (tests, wrappers) still reaches the moved code unchanged.
"""

from __future__ import annotations

import sys

import frappe as _real_frappe


class _ServiceFrappe:
    def __getattr__(self, name: str):
        module = sys.modules.get("huf.ai.gateway_service")
        return getattr(getattr(module, "frappe", _real_frappe), name)


frappe = _ServiceFrappe()
