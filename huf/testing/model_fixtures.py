"""Fixture helpers that pick or create AI Models an Agent may legally use."""


def ensure_non_decision_ai_model(provider=None):
    """Return the name of an ``AI Model`` an Agent may use, creating one if needed.

    The Decision seed patch adds a Decision-only model that Agent validation
    rejects, so fixtures must never take "the first AI Model" blindly. Pass
    ``provider`` to restrict the pick to that provider.
    """
    from huf.huf.doctype.ai_model.ai_model import get_first_non_decision_model

    existing = get_first_non_decision_model(provider)
    if existing:
        return existing
    from huf.testing.factories import make_ai_model

    return make_ai_model(provider=provider).name
