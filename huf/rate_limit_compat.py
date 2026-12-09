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
