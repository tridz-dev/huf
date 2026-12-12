import frappe
from frappe import _
from huf.ai.run_budget import get_current_budget, RunBudgetExceeded


async def _await_tagged(coro, provider_path):
    """Await a provider coroutine and tag the result with the path that served it.

    RunProvider.run() is itself `async def` and awaits the provider directly
    for the primary LiteLLM path (see below), so this wrapper is only used for
    the custom-provider fallback branch, where a coroutine object has no
    __dict__ and assigning `.provider_path` to it directly would raise
    AttributeError. Wrapping defers that assignment until the real result
    exists, after the coroutine has been awaited.
    """
    result = await coro
    try:
        result.provider_path = provider_path
    except (AttributeError, TypeError):
        # Marking is observability, never a reason to fail a run.
        pass
    return result


class RunProvider:
    """
    Central routing layer for AI providers.
    Routes existing providers (OpenAI, Anthropic, Google, OpenRouter) to LiteLLM
    for unified handling while maintaining backward compatibility.

    New providers can be added via LiteLLM without code changes - just create
    AI Provider and AI Model documents with the correct format.
    """

    @staticmethod
    def _assert_not_subscription_cli(provider):
        """Fail closed if a Subscription CLI provider ever reaches RunProvider.

        Structurally unreachable given the passthrough branch in
        `agent_integration.py` (`_execute_agent_run` / `run_agent_stream`
        intercept and return before either ever calls into `RunProvider`) —
        this guard exists only to catch a future code path that bypasses that
        branch by mistake (Track-Item: T-06-C).
        """
        try:
            from huf.ai.subscription.executor import is_subscription_cli_provider

            if is_subscription_cli_provider(provider):
                raise RuntimeError(
                    "RunProvider must never be invoked for a Subscription CLI provider "
                    f"({provider!r}); this indicates the subscription passthrough branch "
                    "in agent_integration.py was bypassed."
                )
        except ImportError:
            # Subscription module unavailable (e.g. partial install) — nothing to guard.
            pass

    @staticmethod
    async def run(agent, enhanced_prompt, provider, model, context=None):
        RunProvider._assert_not_subscription_cli(provider)
        provider_lower = provider.lower()
        original_exception = None

        # Check deadline before dispatching (ST-09.3)
        try:
            budget = get_current_budget()
            budget.check_deadline()
        except RunBudgetExceeded:
            raise

        # 1. Default: Try to run via Unified LiteLLM Provider
        # This supports OpenAI, Anthropic, Google, and 100+ others automatically.
        try:
            from huf.ai.providers import litellm
            result = await litellm.run(agent, enhanced_prompt, provider, model, context=context)
            try:
                result.provider_path = "litellm"
            except (AttributeError, TypeError):
                # Marking is observability, never a reason to fail a run.
                pass
            return result

        except ImportError as e:
            # Handle case where litellm package is missing
            if "litellm" in str(e):
                error_msg = (
                    "LiteLLM package is required but not installed.\n\n"
                    "To install:\n"
                    "1. Run: bench setup requirements\n"
                    "2. Or manually: pip install 'litellm>=1.74.7,!=1.82.7,!=1.82.8,<1.113'\n"
                    "3. Then restart your site: bench restart\n\n"
                    "The litellm package is listed in pyproject.toml dependencies, "
                    "so running 'bench setup requirements' should install it automatically."
                )
                frappe.log_error(
                    f"LiteLLM Import Error: {str(e)}\n\n{error_msg}",
                    "LiteLLM Provider Error",
                )
                frappe.throw(_(error_msg))
            # Some other ImportError: re-raise
            raise

        except Exception as e:
            # A LiteLLM/provider failure (404 retired model, 429 spend cap, 401, 5xx, timeout)
            # must surface as a failure. It must never be masked by re-calling a legacy
            # provider module and storing whatever that returns as a successful reply.
            # The legacy path below is reserved for the case where LiteLLM cannot be used
            # at all (the ImportError branch above), never for API errors.
            frappe.log_error(
                frappe.get_traceback(),
                f"LiteLLM Provider Error: {provider}",
            )
            raise

        # 2. For other providers, try to load custom provider module
        # This allows for future custom providers or gradual migration
        try:
            module_path = f"huf.ai.providers.{provider_lower}"
            module = frappe.get_module(module_path)
        except ImportError:
            # Provider module doesn't exist - suggest using LiteLLM format
            frappe.throw(
                _(
                    "Provider '{provider}' not found. "
                    "For LiteLLM-supported providers, ensure model name includes provider prefix "
                    "(e.g., 'xai/grok-4' for Grok, 'mistral/mistral-large' for Mistral)."
                ).format(provider=provider)
            )

        if not hasattr(module, "run"):
            frappe.throw(_(f"Provider {provider} is missing a run() function"))

        try:
            return await _await_tagged(
                module.run(agent, enhanced_prompt, provider, model, context=context),
                "legacy_fallback",
            )
        except Exception:
            # If custom module existed but failed, raise the original LiteLLM error if present
            if original_exception:
                raise original_exception
            raise

    @staticmethod
    def run_stream(agent, enhanced_prompt, provider, model, context=None):
        """
        Streaming version of run() - yields chunks instead of returning final result.

        Routes streaming requests to LiteLLM for supported providers.

        Deliberately left as a plain (non-async) `def`, unlike `run()`: this does
        NOT share run()'s former unawaited-coroutine bug (see ST-R5.9). `litellm.
        run_stream()` is an `async def` function whose body contains `yield`,
        making it an async-generator function. Calling an async-generator
        function does not execute any of its body and does not need `await` --
        it synchronously returns an async-generator object, with all real work
        deferred until the caller does `async for chunk in stream`. The one
        caller (`huf/ai/agent/integration.py`, `stream = RunProvider.run_stream(...)`
        followed by `async for` over it) already consumes it that way, so no
        change is needed here.
        """
        RunProvider._assert_not_subscription_cli(provider)
        try:
            from huf.ai.providers import litellm
            return litellm.run_stream(
                agent, enhanced_prompt, provider, model, context=context
            )
        except ImportError as e:
            error_msg = (
                "LiteLLM package is required for streaming but not installed.\n\n"
                "To install:\n"
                "1. Run: bench setup requirements\n"
                "2. Or manually: pip install 'litellm>=1.74.7,!=1.82.7,!=1.82.8,<1.113'\n"
                "3. Then restart your site: bench restart"
            )
            frappe.log_error(
                f"LiteLLM Import Error: {str(e)}\n\n{error_msg}",
                "LiteLLM Streaming Error",
            )
            frappe.throw(_(error_msg))
        except Exception as e:
            frappe.log_error(
                frappe.get_traceback(),
                f"LiteLLM Streaming Error: {provider}",
            )
            frappe.throw(_(f"Error streaming from provider {provider}: {str(e)}"))

        # For other providers, streaming not yet supported
        # frappe.throw(
        #     _("Streaming not yet supported for provider '{provider}'. "
        #       "Please use run() for non-streaming requests.").format(provider=provider)
        # )
