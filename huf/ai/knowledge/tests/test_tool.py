
import frappe
from frappe.tests import IntegrationTestCase
from unittest.mock import patch, MagicMock
from huf.ai.knowledge.tool import (
    create_knowledge_search_tool,
    handle_knowledge_search,
    create_get_knowledge_sources_tool,
    handle_get_knowledge_sources
)

class TestKnowledgeTool(IntegrationTestCase):
    def setUp(self):
        # Create dependencies
        # Provider name becomes the LiteLLM model routing prefix and must be a
        # single word (see AI Provider.validate_provider_name) — "Test Provider"
        # throws ValidationError on insert.
        if not frappe.db.exists("AI Provider", "TestProvider"):
            frappe.get_doc({
                "doctype": "AI Provider",
                "provider_name": "TestProvider",
                "provider_brand": "openai",
                "api_key": "dummy-key"
            }).insert(ignore_permissions=True)

        if not frappe.db.exists("AI Model", "gpt-4"):
            frappe.get_doc({
                "doctype": "AI Model",
                "model_name": "gpt-4",
                "provider": "TestProvider"
            }).insert(ignore_permissions=True)
            
        self.source_1 = "Test Source Mandatory"
        if not frappe.db.exists("Knowledge Source", self.source_1):
            frappe.get_doc({
                "doctype": "Knowledge Source",
                "source_name": self.source_1,
                "scope": "Global",
                "storage_mode": "Frappe File",
                "knowledge_type": "sqlite_fts",
                "status": "Ready",
                "chunk_size": 512,
                "chunk_overlap": 50
            }).insert(ignore_permissions=True)

        self.source_2 = "Test Source Optional"
        if not frappe.db.exists("Knowledge Source", self.source_2):
            frappe.get_doc({
                "doctype": "Knowledge Source",
                "source_name": self.source_2,
                "scope": "Global",
                "storage_mode": "Frappe File",
                "knowledge_type": "sqlite_fts",
                "status": "Ready",
                "chunk_size": 512,
                "chunk_overlap": 50
            }).insert(ignore_permissions=True)

        self.agent_name = "Test Tool Agent"
        if frappe.db.exists("Agent", self.agent_name):
            frappe.delete_doc("Agent", self.agent_name, force=True)
        
        doc = frappe.get_doc({
            "doctype": "Agent",
            "agent_name": self.agent_name,
            "provider": "TestProvider",
            "model": "gpt-4",
            "instructions": "You are a test agent.",
            "agent_knowledge": [
                {
                    "knowledge_source": self.source_1,
                    "mode": "Mandatory",
                    "priority": 10
                },
                {
                    "knowledge_source": self.source_2,
                    "mode": "Optional",
                    "priority": 5
                }
            ]
        })
        doc.insert(ignore_permissions=True)
        
    def tearDown(self):
        frappe.delete_doc("Agent", self.agent_name, force=True)
        if frappe.db.exists("Knowledge Source", self.source_1):
            frappe.delete_doc("Knowledge Source", self.source_1, force=True)
        if frappe.db.exists("Knowledge Source", self.source_2):
            frappe.delete_doc("Knowledge Source", self.source_2, force=True)

    def test_create_knowledge_search_tool(self):
        tool = create_knowledge_search_tool(self.agent_name)
        self.assertIsNotNone(tool)
        self.assertEqual(tool["tool_name"], "knowledge_search")
        # Check description contains both sources
        self.assertIn(self.source_1, tool["description"])
        self.assertIn(self.source_2, tool["description"])
        self.assertIn("(Mandatory)", tool["description"])
        self.assertIn("(Optional)", tool["description"])

    def test_handle_knowledge_search_allowed_sources(self):
        # Mock actual search to avoid backend calls
        with patch("huf.ai.knowledge.tool._knowledge_search") as mock_search:
            mock_search.return_value = [{"text": "Result 1", "title": "Doc 1", "score": 0.9, "source": self.source_1}]
            
            # Test explicit search in Mandatory source (now allowed)
            res = handle_knowledge_search(self.agent_name, "query", self.source_1)
            self.assertIn("Result 1", res)
            self.assertIn(self.source_1, res)
            
            # Test explicit search in Optional source
            mock_search.return_value = [{"text": "Result 2", "title": "Doc 2", "score": 0.8, "source": self.source_2}]
            res = handle_knowledge_search(self.agent_name, "query", self.source_2)
            self.assertIn("Result 2", res)
            
    def test_handle_knowledge_search_invalid_source(self):
        res = handle_knowledge_search(self.agent_name, "query", "NonExistent")
        self.assertIn("Error: Knowledge source 'NonExistent' is not available", res)
        # Check that it lists available sources
        self.assertIn(self.source_1, res)
        self.assertIn(self.source_2, res)

    def test_create_get_knowledge_sources_tool(self):
        tool = create_get_knowledge_sources_tool(self.agent_name)
        self.assertIsNotNone(tool)
        self.assertEqual(tool["tool_name"], "get_knowledge_sources")

    def test_handle_get_knowledge_sources(self):
        res = handle_get_knowledge_sources(self.agent_name)
        self.assertIn("Available Knowledge Sources:", res)
        self.assertIn(self.source_1, res)
        self.assertIn("Mandatory", res)
        self.assertIn(self.source_2, res)
        self.assertIn("Optional", res)

    def test_turned_off_link_is_not_used(self):
        agent = frappe.get_doc("Agent", self.agent_name)
        agent.agent_knowledge[1].enabled = 0
        agent.save(ignore_permissions=True)
        self.assertNotIn(self.source_2, create_knowledge_search_tool(self.agent_name)["description"])
        self.assertIn("not available", handle_knowledge_search(self.agent_name, "q", self.source_2))
        self.assertNotIn(self.source_2, handle_get_knowledge_sources(self.agent_name))
        from huf.ai.knowledge.retriever import get_optional_knowledge
        self.assertEqual(get_optional_knowledge(self.agent_name), [])

    def test_headings_stop_at_the_persisted_citation_cap(self):
        from huf.ai.knowledge.citations import MAX_PERSISTED
        results = [{"text": f"R{i}", "title": "D", "score": 0.5, "source": self.source_1} for i in range(8)]
        persisted = {}
        frappe.flags.huf_current_agent_run_id = "RUN-CAP-TEST"
        try:
            with patch("huf.ai.knowledge.tool._knowledge_search", return_value=results), \
                patch("huf.ai.knowledge.citations._load_existing", return_value=[]), \
                patch.object(frappe.db, "set_value", side_effect=lambda d, n, f, v: persisted.__setitem__("v", v)):
                last = ""
                for _ in range((MAX_PERSISTED // 8) + 2):
                    last = handle_knowledge_search(self.agent_name, "q", self.source_1)
        finally:
            frappe.flags.huf_current_agent_run_id = None
        import json
        import re

        headings = [int(n) for n in re.findall(r"## \[(\d+)\]", last)]
        self.assertLessEqual(max(headings, default=0), MAX_PERSISTED)
        self.assertEqual(len(json.loads(persisted["v"])), MAX_PERSISTED)

    def test_hash_mention_limits_the_tool_to_that_source(self):
        with patch("huf.ai.knowledge.scope.current_run_scope", return_value=[self.source_2]), \
            patch("huf.ai.knowledge.tool.current_run_scope", return_value=[self.source_2]):
            desc = create_knowledge_search_tool(self.agent_name)["description"]
            self.assertIn(self.source_2, desc)
            self.assertNotIn(self.source_1, desc)
            self.assertIn("not available", handle_knowledge_search(self.agent_name, "q", self.source_1))

    def test_seam_scope_citations_and_agent_log(self):
        """Tool -> internal _knowledge_search: scope narrows, citations reserved, log carries agent."""
        from huf.ai.knowledge import retriever
        row = {"text": "T", "title": "D", "score": 0.9, "source": self.source_2}
        outcome = {
            "results": [row], "excluded": [], "errors": [],
            "stats": {"per_source": [{"source": self.source_2, "skipped": False, "latency_ms": 1}]},
        }
        logged, seen, reserved = [], {}, []

        def fake_run(query, sources, **kw):
            seen["sources"] = list(sources)
            return outcome

        with patch("huf.ai.knowledge.scope.current_run_scope", return_value=[self.source_2]), \
            patch("huf.ai.knowledge.tool.current_run_scope", return_value=[self.source_2]), \
            patch.object(retriever, "run_search", side_effect=fake_run), \
            patch.object(retriever, "write_log", side_effect=lambda **kw: logged.append(kw)), \
            patch("huf.ai.knowledge.tool.reserve_citations",
                  side_effect=lambda r: (reserved.append(r), [{"n": 1}])[1]):
            out = handle_knowledge_search(self.agent_name, "q")
        self.assertEqual(seen["sources"], [self.source_2])
        self.assertEqual(len(reserved), 1)
        self.assertIn("## [1] D", out)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]["agent"], self.agent_name)

    def test_public_endpoint_cannot_forge_agent(self):
        import inspect

        from huf.ai.knowledge import retriever

        self.assertNotIn("agent", inspect.signature(retriever.knowledge_search).parameters)
        with patch.object(retriever, "_knowledge_search", return_value=[]) as m, \
            patch.object(frappe, "has_permission", return_value=True):
            retriever.knowledge_search("q", knowledge_source=self.source_1)
        self.assertIsNone(m.call_args.kwargs["agent"])
        self.assertFalse(m.call_args.kwargs["ignore_permissions"])


class TestNoCoverageMessage(IntegrationTestCase):
    def test_empty_results_say_documents_do_not_cover_this(self):
        from huf.ai.knowledge import tool as t
        with patch.object(t, "_get_allowed_knowledge_sources", return_value=["KS"]), \
            patch.object(t, "_agent_search_settings", return_value=(None, "semantic")), \
            patch.object(t, "_knowledge_search", return_value=[]), \
            patch.object(t, "get_search_diagnostics", return_value=[]):
            out = t.handle_knowledge_search("A", "do you price match?")
        self.assertIn("The documents do not cover this. Do not state a policy you did not find.", out)
