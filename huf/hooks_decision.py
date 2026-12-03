"""Decision Runtime hook values for huf (imported by ``huf/hooks.py``)."""

# Decision Runtime backend adapters are declared by installed apps. Runtime
# configuration stores only these stable adapter IDs, never import paths.
huf_decision_backends = {
    "fake": "huf.ai.decision.backends.fake.FakeDecisionBackend",
}

DECISION_CHAIN_CACHE_INVALIDATOR = "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"
