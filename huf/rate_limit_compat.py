"""Version-tolerant wrapper around ``frappe.rate_limiter.rate_limit``.

``user_based`` only exists in Frappe v16 and develop. Frappe v15 has no such
parameter, so passing it raises ``TypeError`` at decoration time (module
import). This wrapper forwards it only when the installed signature accepts it.
"""

import inspect

from frappe.rate_limiter import rate_limit


def supports_user_based() -> bool:
	try:
		return "user_based" in inspect.signature(rate_limit).parameters
	except (TypeError, ValueError):
		return False


def compat_rate_limit(**kwargs):
	if not supports_user_based():
		kwargs.pop("user_based", None)
	return rate_limit(**kwargs)


def supports_endpoint() -> bool:
	try:
		return "endpoint" in inspect.signature(rate_limit).parameters
	except (TypeError, ValueError):
		return False


def hit_counter(counter: str, limit: int, seconds: int, ip_based: bool) -> None:
	"""Count one hit against ``counter``; raise ``RateLimitExceededError`` over ``limit``.

	Frappe v16 keys the counter through ``rate_limit(endpoint=..., user_based=...)``.
	Frappe v15 has neither parameter (and refuses a call with no key and no IP
	flag), so there a direct redis fixed-window counter keyed on ``counter`` is used.
	"""
	if supports_endpoint():
		rate_limit(
			limit=limit,
			seconds=seconds,
			ip_based=ip_based,
			user_based=not ip_based,
			endpoint=counter,
		)(lambda: None)()
		return

	import frappe

	key = f"huf-rl:{counter}"
	if ip_based:
		key += f":{getattr(frappe.local, 'request_ip', None) or ''}"
	cache = frappe.cache()
	rkey = cache.make_key(key)
	count = cache.incrby(rkey, 1)
	if count == 1:
		cache.expire(rkey, seconds)
	if count > limit:
		raise frappe.RateLimitExceededError
