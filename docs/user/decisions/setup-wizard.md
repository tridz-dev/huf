# Setup wizard: add a decision model

The wizard adds a decision model without code or JSON editing. Open
**Decisions > Models > Add model** (or `/decision-models/setup`). It has five
steps.

1. **Pick.** Choose a catalog entry, such as Clef Flash or GPT-6 Luna, or choose
   **Custom endpoint** for any service that speaks a supported wire format.
   Catalog entries from installed apps appear here too.
2. **Credentials.** Enter the base URL if the entry needs one, and the API key.
   The key is saved to the provider's password field. It is never shown again.
3. **Capabilities.** Confirm what the model can do: select, judge, score,
   parallel questions, probabilities, confidence. Catalog entries fill these in.
   For a custom endpoint, you set them by hand. Turn on only what you tested.
4. **Test.** Huf sends a small test decision. You see the status, latency and
   any error reason. A failed test does not save a working deployment.
5. **Done.** The model and its deployment are saved. Use it in a policy or a
   binding.

## Catalog presets are disabled

The built-in presets (Jev, Clef, Clef Flash, GPT-6 Luna, Perplexity, Laya) are
listed but disabled. They have no keys and no deployments. Enabling one means
completing the wizard with your own key.

Some facts on these presets are unverified (endpoints, model ids, capability
flags). Check the vendor's current documentation before you enable one. The
wizard's test step is the real check.

## Custom endpoints

Use **Custom endpoint** for a self-hosted engine or a service that is not in
the catalog. Choose the wire format, enter the base URL and model id, then set
the capabilities. To make a model appear in the pick list for every site, see
[Add a model without code](add-model-without-code.md). Keep the first deployment in Shadow mode until the test
results match what you expect.

## Errors you may see

| Message | Meaning | What to do |
|---|---|---|
| Key rejected | The provider refused the key. | Check the key and its plan. |
| Endpoint unreachable | Huf could not connect. | Check the base URL and network. |
| Model not found | The model id is wrong. | Check the provider's model list. |
| Transport not available | An optional library is missing. | Ask an admin to install it, or pick another wire format. |

## Unverified

- Wizard step names and button labels follow the contract. Confirm them in the
  merged UI.
