"""compat_rate_limit must not pass ``user_based`` to Frappe v15's rate_limit."""

import importlib.util
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


def _load(rate_limit):
    saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.rate_limiter")}
    frappe = types.ModuleType("frappe")
    rl = types.ModuleType("frappe.rate_limiter")
    rl.rate_limit = rate_limit
    frappe.rate_limiter = rl
    sys.modules["frappe"], sys.modules["frappe.rate_limiter"] = frappe, rl
    try:
        spec = importlib.util.spec_from_file_location("rlc_under_test", os.path.join(ROOT, "rate_limit_compat.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class TestRateLimitCompat(unittest.TestCase):
    def test_v15_signature_drops_user_based(self):
        seen = {}

        def rate_limit(key=None, limit=5, seconds=24 * 60 * 60, methods="ALL", ip_based=True):
            seen.update(key=key, ip_based=ip_based)
            return lambda f: f

        mod = _load(rate_limit)
        mod.compat_rate_limit(key="agent_name", limit=20, seconds=60, ip_based=True, user_based=True)(lambda: 1)
        self.assertEqual(seen, {"key": "agent_name", "ip_based": True})

    def test_v16_signature_forwards_user_based(self):
        seen = {}

        def rate_limit(key=None, limit=5, seconds=60, methods="ALL", ip_based=True, user_based=False):
            seen["user_based"] = user_based
            return lambda f: f

        mod = _load(rate_limit)
        mod.compat_rate_limit(key="k", user_based=True)(lambda: 1)
        self.assertIs(seen["user_based"], True)

    def test_v15_hit_counter_uses_cache_not_endpoint(self):
        calls = []

        def rate_limit(key=None, limit=5, seconds=60, methods="ALL", ip_based=True):
            calls.append("rate_limit")
            return lambda f: f

        class Cache:
            n = 0
            def make_key(self, k): return "p|" + k
            def incrby(self, k, v):
                Cache.n += v
                return Cache.n
            def expire(self, k, s): calls.append(("expire", s))

        class Exceeded(Exception):
            pass

        mod = _load(rate_limit)
        frappe = types.ModuleType("frappe")
        frappe.cache = lambda: Cache()
        frappe.local = types.SimpleNamespace(request_ip="1.2.3.4")
        frappe.RateLimitExceededError = Exceeded
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        try:
            mod.hit_counter("c", 2, 60, ip_based=False)
            mod.hit_counter("c", 2, 60, ip_based=False)
            with self.assertRaises(Exceeded):
                mod.hit_counter("c", 2, 60, ip_based=False)
        finally:
            if saved is None:
                sys.modules.pop("frappe", None)
            else:
                sys.modules["frappe"] = saved
        self.assertNotIn("rate_limit", calls)
        self.assertEqual(calls, [("expire", 60)])

    def test_v16_hit_counter_forwards_endpoint(self):
        seen = {}

        def rate_limit(key=None, limit=5, seconds=60, methods="ALL", ip_based=True, user_based=False, endpoint=None):
            seen.update(endpoint=endpoint, user_based=user_based)
            return lambda f: f

        mod = _load(rate_limit)
        mod.hit_counter("huf-api-v1-key:x", 5, 60, ip_based=False)
        self.assertEqual(seen, {"endpoint": "huf-api-v1-key:x", "user_based": True})


if __name__ == "__main__":
    unittest.main()
