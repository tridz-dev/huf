app_name = "acme_decision"
app_title = "Acme Decision"

# Adapter id -> dotted path of the backend class. Huf stores only the id.
huf_decision_backends = {
	"acme_judge": "acme_decision.backends.acme.AcmeJudgeBackend",
}

# Dotted paths of callables that return a list of catalog entry dicts.
huf_decision_catalog = [
	"acme_decision.catalog.entries",
	"acme_decision.catalog.catalog_only_entries",
]
