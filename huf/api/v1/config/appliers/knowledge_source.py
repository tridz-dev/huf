"""Knowledge Source applier (`kind: KnowledgeSource`).

Only credential-free backends can be declared (same rule as the v1
knowledge endpoints); connection-bearing stores are configured in desk.
"""

from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec

STR, INT = FieldSpec("str"), FieldSpec("int")


class KnowledgeSourceApplier(Applier):
	kind = "KnowledgeSource"
	doctype = "Knowledge Source"
	name_field = "source_name"
	scalars = {
		"description": STR,
		"knowledge_type": FieldSpec("str", ("sqlite_fts", "sqlite_vec", "sqlite_hybrid")),
		"scope": FieldSpec("str", ("Site", "Workspace", "Agent", "Global")),
		"embedding_provider": STR,
		"embedding_model": STR,
		"chunk_size": INT,
		"chunk_overlap": INT,
		"disabled": FieldSpec("bool"),
	}
	create_defaults = {"knowledge_type": "sqlite_fts", "scope": "Site", "storage_mode": "Frappe File"}
