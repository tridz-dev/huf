"""Give the seeded sample policies the seeded Jev model as default_model.

Without a default model the REST decisions/run endpoint cannot run them. Policies that
already have a model, and sites without the seeded model or policies, are left alone.
"""

from huf.ai.decision.seeds.default_model import fill_seeded_policy_default_model


def execute():
	fill_seeded_policy_default_model()
