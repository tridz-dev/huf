"""Decision Runtime hook values for huf (imported by ``huf/hooks.py``)."""

# Decision Runtime backend adapters are declared by installed apps. Runtime
# configuration stores only these stable adapter IDs, never import paths.
huf_decision_backends = {
    "fake": "huf.ai.decision.backends.fake.FakeDecisionBackend",
}

DECISION_CHAIN_CACHE_INVALIDATOR = "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"

# Decision Runtime transports (wire protocols). Built-ins cannot be overridden.
# "litellm_sdk" is optional and reports itself unavailable when litellm is missing or too old.
huf_decision_transports = {
    "systemone": "huf.ai.decision.transports.systemone_http.SystemOneTransport",
    "openai_decisions": "huf.ai.decision.transports.openai_decisions_http.OpenAIDecisionsTransport",
    "litellm_proxy_systemone": "huf.ai.decision.transports.litellm_proxy.LiteLLMProxySystemOneTransport",
    "litellm_proxy_decisions": "huf.ai.decision.transports.litellm_proxy.LiteLLMProxyDecisionsTransport",
    "litellm_sdk": "huf.ai.decision.transports.litellm_sdk.LiteLLMSDKTransport",
}

# Third-party apps list dotted callables that return a list of catalog entry dicts.
huf_decision_catalog = ["huf.ai.decision.catalog.builtin.hook_entries"]
