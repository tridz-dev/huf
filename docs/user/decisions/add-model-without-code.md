# Add a model without code

Some new decision models speak a wire format Huf already supports. For those you
add data, not code. Two examples: a newer Clef variant (System One wire) and a
newer GPT-6 Luna variant (OpenAI Decisions wire). Pick the route that fits.

## Route 1: Custom endpoint in the wizard

Nothing to install. Use this for one site.

1. Open **Decisions > Models > Add model** and choose **Custom endpoint
   (System One)** for a Clef-like model, or **Custom endpoint (OpenAI
   Decisions)** for a GPT-6 Luna-like model.
2. Enter the provider's base URL, the model id exactly as the provider lists it,
   and your API key.
3. Turn on only the capabilities you have tested. A Clef-like model usually
   supports select, judge and score. An OpenAI Decisions model does not return
   probabilities or confidence.
4. Run the test. When it passes, the deployment is switched on.

Start the first binding in Shadow mode.

## Route 2: A catalog-only app

Use this when several sites should see the model in the pick list. An app lists
catalog entries in a hook. It contains data only.

`my_models/hooks.py`:

```python
app_name = "my_models"
huf_decision_catalog = ["my_models.catalog.entries"]
```

`my_models/catalog.py`:

```python
def entries():
	return [
		{   # Clef-like: System One wire
			"key": "cloudflare/clef-next",
			"label": "Cloudflare Clef Next",
			"vendor": "Cloudflare",
			"family": "Clef",
			"adapter_id": "jev_system_one",
			"wire_protocol": "systemone",
			"endpoint_path": "/v1/systemone",
			"provider_model_id": "clef-next",
			"capabilities": {"supports_select": True, "supports_judge": True, "supports_score": True,
				"supports_parallel_questions": True},
			"needs": ["api_key", "base_url"],
			"verification": "unverified",
		},
		{   # GPT-6 Luna-like: OpenAI Decisions wire
			"key": "openai/gpt-6-luna-mini",
			"label": "OpenAI GPT-6 Luna Mini Decisions",
			"vendor": "OpenAI",
			"family": "GPT-6 Luna",
			"adapter_id": "jev_system_one",
			"wire_protocol": "openai_decisions",
			"default_base_url": "https://api.openai.com",
			"endpoint_path": "/v1/decisions",
			"provider_model_id": "gpt-6-luna-mini",
			"capabilities": {"supports_select": True, "supports_judge": True, "supports_score": True,
				"supports_parallel_questions": True},
			"needs": ["api_key"],
			"verification": "unverified",
		},
	]
```

Both entries use the `jev_system_one` method (the System One semantic adapter).
The wire decides how the request reaches the provider. The model ids, base URLs
and capability flags above are examples; copy the real values from the
provider's documentation. Do not put keys or prices in the file.

Install the app, clear the cache and restart the bench. The entries now appear
in step 1 of the wizard. Choose one, enter your key (and base URL if asked) and
run the test. A key that already exists in the built-in list, for example
`cloudflare/clef`, is ignored, so give a new model its own key.

Rules for the entry fields are in
[decision-backends.md](../../extending/decision-backends.md#registering-a-backend-from-an-installed-app).
A mistake in an entry does not break the wizard: the entry is left out and an
Error Log row titled "Decision catalog entry skipped" says why.

## Unverified

- Real Clef and GPT-6 Luna base URLs, model ids and capability flags. The
  examples are made up; the wizard test is the real check.
