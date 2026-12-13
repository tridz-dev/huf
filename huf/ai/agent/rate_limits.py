"""Shared rate-limit configuration for the public run APIs.

Logged-in callers are limited per authenticated user (not per IP), so a client
cannot dodge the limit by sending a different ``X-Forwarded-For`` per request.
Guests can only be keyed on the client IP, which Frappe derives from the first
``X-Forwarded-For`` entry: deployments exposing ``allow_guest`` agents MUST run
behind a reverse proxy that overwrites (not appends to) ``X-Forwarded-For`` /
``X-Real-IP`` with the real peer address, or the guest limit is bypassable.
"""

from frappe.rate_limiter import rate_limit

run_agent_rate_limit = rate_limit(key="agent_name", limit=20, seconds=60, ip_based=True, user_based=True)
