"""Providers whose people must link their own account before anything runs.

For these providers an unlinked sender only ever receives a private connect
prompt, so an ``Open`` direct-message policy is safe: the identity link is the
authorization. Kept dependency-free so doctypes and services can both import it.
"""

IDENTITY_REQUIRED_PROVIDERS = frozenset({"slack", "microsoft teams"})


def is_identity_required(provider) -> bool:
	return str(provider or "").strip().lower() in IDENTITY_REQUIRED_PROVIDERS


OPEN_DIRECT_MESSAGE = "Public direct-message gateways are not available for this channel."
OPEN_ACK_MESSAGE = "To open this WhatsApp number to everyone, tick 'Anyone may message this number'."
OPEN_LIMIT_MESSAGE = "An open WhatsApp number needs a limit on messages per sender. Set 'Inbound messages per sender' above 0."


def open_direct_problem(provider, acknowledged, sender_limit) -> str:
	"""Why a gateway cannot have an ``Open`` direct-message policy ("" when it can).

	Identity-required providers are open by design (the link is the authorization). WhatsApp can be opened
	on purpose: the owner must tick the acknowledgement and keep the per-sender message limit on (opt-out with
	STOP is always honoured). Every other provider stays refused."""
	if is_identity_required(provider):
		return ""
	if str(provider or "").strip().lower() != "whatsapp":
		return OPEN_DIRECT_MESSAGE
	if not acknowledged:
		return OPEN_ACK_MESSAGE
	if int(sender_limit or 0) <= 0:
		return OPEN_LIMIT_MESSAGE
	return ""
