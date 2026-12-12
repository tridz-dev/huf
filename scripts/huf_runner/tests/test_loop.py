import json
import logging
import threading
import unittest

from huf_runner.client import ApiError, LeaseFenced
from huf_runner.loop import JobContext, RunLoop, openai_tools

from .fakes import FakeApi, job, reply, scripted_llm, tool_call


def run(api, llm, j=None, **kw):
	ctx = JobContext(j or job())
	kw.setdefault("poll_s", 0)
	kw.setdefault("sleep", lambda s: None)
	if kw.get("raw_key_lease"):
		kw["llm"] = llm
	else:
		api.llm = llm  # default path: the fake API plays the model proxy
	return ctx, RunLoop(api, ctx, **kw).run()


class TestLoop(unittest.TestCase):
	def test_plain_answer_completes_with_usage_and_events(self):
		api = FakeApi()
		ctx, res = run(api, scripted_llm(reply("hello", i=7, o=3, c=2)))
		result, usage = api.completed["RUN-1"]
		self.assertEqual((result["status"], result["output"]), ("success", "hello"))
		self.assertEqual(usage, {"input_tokens": 7, "output_tokens": 3, "cached_tokens": 2})
		seqs = [e["seq"] for e in api.events]
		self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
		self.assertEqual(api.events[0]["type"], "run.started")
		self.assertEqual(res["status"], "Success")

	def test_tool_roundtrip_proxied_to_huf_and_usage_summed(self):
		api = FakeApi()
		llm = scripted_llm(reply("", [tool_call("c1", args={"x": 5})], i=10, o=1), reply("done", i=20, o=2))
		ctx, _ = run(api, llm)
		self.assertEqual(api.tool_calls, [{"tool_name": "echo", "call_id": "c1", "args": {"x": 5}}])
		tool_msgs = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
		self.assertEqual(tool_msgs[0]["tool_call_id"], "c1")
		self.assertIn("echo", tool_msgs[0]["content"])
		self.assertEqual(
			api.completed["RUN-1"][1], {"input_tokens": 30, "output_tokens": 3, "cached_tokens": 0}
		)

	def test_default_uses_model_proxy_and_never_leases_a_key(self):
		api = FakeApi()
		llm = scripted_llm(reply("a", [tool_call("c1")]), reply("b"))
		run(api, llm)
		self.assertEqual(api.credentials, 0)
		self.assertEqual(len(api.model_requests), 2)
		self.assertEqual(api.stream_requests, [])
		run_id, token, request = api.model_requests[0]
		self.assertEqual((run_id, token), ("RUN-1", "tok0"))
		self.assertNotIn("model", request)  # HUF uses the run's own model
		self.assertEqual(request["tools"][0]["function"]["name"], "echo")
		self.assertNotIn("sk-leased", json.dumps(api.model_requests))

	def test_proxy_request_drops_params_the_server_would_reject(self):
		api = FakeApi()
		j = job()
		j["manifest"]["manifest"]["model"]["params"] = {
			"temperature": 0.2,
			"api_base": "http://evil",
			"api_key": "x",
		}
		run(api, scripted_llm(reply("ok")), j=j)
		self.assertEqual(api.model_requests[0][2]["params"], {"temperature": 0.2})

	def test_proxy_usage_summed_across_turns(self):
		api = FakeApi()
		run(api, scripted_llm(reply("", [tool_call("c1")], i=4, o=1), reply("x", i=6, o=2, c=3)))
		self.assertEqual(
			api.completed["RUN-1"][1], {"input_tokens": 10, "output_tokens": 3, "cached_tokens": 3}
		)

	def test_streaming_uses_model_stream_only(self):
		api = FakeApi()
		_, res = run(api, scripted_llm(reply("", [tool_call("c1")]), reply("streamed")), stream=True)
		self.assertEqual(api.model_requests, [])
		self.assertEqual(len(api.stream_requests), 2)
		self.assertEqual(api.credentials, 0)
		self.assertEqual(api.completed["RUN-1"][0]["output"], "streamed")
		self.assertEqual(len(api.tool_calls), 1)
		self.assertEqual(res["status"], "Success")

	def test_stream_error_event_fails_the_run(self):
		api = FakeApi()
		api.stream_fail = "provider exploded"
		run(api, scripted_llm(reply("x")), stream=True)
		result, _ = api.completed["RUN-1"]
		self.assertEqual(result["status"], "failed")
		self.assertIn("provider exploded", result["error"])

	def test_proxy_refusal_fails_the_run_with_the_server_message(self):
		api = FakeApi()

		def refuse(*a, **k):
			raise ApiError(403, "model not allowed")

		api.model_completion = refuse
		run(api, scripted_llm())
		self.assertIn("model not allowed", api.completed["RUN-1"][0]["error"])

	def test_raw_key_lease_only_when_asked(self):
		api = FakeApi()
		llm = scripted_llm(reply("a", [tool_call("c1")]), reply("b"))
		run(api, llm, raw_key_lease=True, model_prefix="openai/")
		self.assertEqual(api.credentials, 2)  # re-requested every turn
		self.assertEqual(api.model_requests, [])
		self.assertEqual({c["api_key"] for c in llm.calls}, {"sk-leased"})
		self.assertEqual(llm.calls[0]["model"], "openai/m")

	def test_raw_key_never_logged_or_in_events(self):
		api = FakeApi()
		with self.assertLogs("huf_runner", level="DEBUG") as logs:
			logging.getLogger("huf_runner").debug("start")
			run(api, scripted_llm(reply("a")), raw_key_lease=True)
		self.assertNotIn("sk-leased", "\n".join(logs.output) + json.dumps(api.events))

	def test_tools_schema(self):
		self.assertEqual(openai_tools(None), [])

	def test_approval_required_is_polled_until_decided(self):
		api = FakeApi(
			tool_script={
				"c1": [
					{"status": "approval_required"},
					{"status": "approval_required"},
					{"status": "ok", "result": 1},
				]
			}
		)
		sleeps = []
		llm = scripted_llm(reply("", [tool_call("c1")]), reply("done"))
		run(api, llm, sleep=sleeps.append, poll_s=0.5)
		self.assertEqual(len(api.tool_calls), 3)
		self.assertEqual(len(sleeps), 2)
		self.assertEqual({c["call_id"] for c in api.tool_calls}, {"c1"})  # same idempotency key

	def test_approval_timeout_denies(self):
		api = FakeApi(tool_script={"c1": [{"status": "approval_required"}]})
		llm = scripted_llm(reply("", [tool_call("c1")]), reply("gave up"))
		run(api, llm, approval_timeout_s=-1)
		msg = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"][0]
		self.assertIn("approval timed out", msg["content"])

	def test_denied_tool_result_fed_back_to_model(self):
		api = FakeApi(tool_script={"c1": [{"status": "denied", "error": "nope"}]})
		llm = scripted_llm(reply("", [tool_call("c1")]), reply("ok"))
		run(api, llm)
		self.assertIn("nope", [m for m in llm.calls[1]["messages"] if m["role"] == "tool"][0]["content"])

	def test_unknown_tool_and_bad_args_never_reach_huf(self):
		api = FakeApi()
		llm = scripted_llm(
			reply(
				"",
				[
					tool_call("c1", name="rm_rf"),
					{"id": "c2", "name": "echo", "arguments": "{nope"},
					{"id": "c3", "name": "echo", "arguments": "[1]"},
				],
			),
			reply("ok"),
		)
		run(api, llm)
		self.assertEqual(api.tool_calls, [])
		self.assertEqual(api.completed["RUN-1"][0]["status"], "success")

	def test_llm_error_completes_failed_without_leaking_key(self):
		def boom(*a, **k):
			raise RuntimeError("provider down")

		api = FakeApi()
		_, res = run(api, boom)
		result, _ = api.completed["RUN-1"]
		self.assertEqual(result["status"], "failed")
		self.assertIn("provider down", result["error"])
		self.assertNotIn("sk-leased", json.dumps(api.events) + json.dumps(result))
		self.assertEqual(res["status"], "Failed")
		self.assertEqual(api.events[-1]["type"], "run.error")

	def test_max_turns_fails(self):
		api = FakeApi()
		llm = scripted_llm(*[reply("", [tool_call(f"c{i}")]) for i in range(3)])
		run(api, llm, j=job(max_turns=2))
		self.assertEqual(api.completed["RUN-1"][0]["status"], "failed")
		self.assertIn("max turns", api.completed["RUN-1"][0]["error"])

	def test_missing_inline_messages_fails_clearly(self):
		api = FakeApi()
		run(api, scripted_llm(), j=job(messages=[]))
		self.assertIn("inline_messages", api.completed["RUN-1"][0]["error"])

	def test_cancel_before_turn_completes_cancelled(self):
		api = FakeApi()
		ctx = JobContext(job())
		ctx.cancel.set()
		llm = scripted_llm()
		api.llm = llm
		RunLoop(api, ctx).run()
		self.assertEqual(api.completed["RUN-1"][0]["status"], "cancelled")
		self.assertEqual(llm.calls, [])

	def test_cancel_during_approval_wait(self):
		api = FakeApi(tool_script={"c1": [{"status": "approval_required"}]})
		ctx = JobContext(job())
		sleeps = []

		def sleep(s):
			sleeps.append(s)
			ctx.cancel.set()

		api.llm = scripted_llm(reply("", [tool_call("c1")]))
		RunLoop(api, ctx, sleep=sleep, poll_s=0).run()
		self.assertEqual(api.completed["RUN-1"][0]["status"], "cancelled")
		self.assertEqual(len(sleeps), 1)

	def test_fenced_lease_abandons_without_complete(self):
		api = FakeApi()
		ctx = JobContext(job())
		ctx.fenced.set()
		with self.assertRaises(LeaseFenced):
			api.llm = scripted_llm(reply("x"))
			RunLoop(api, ctx).run()
		self.assertEqual(api.completed, {})

	def test_fence_on_complete_propagates(self):
		api = FakeApi()
		api.fence = True
		with self.assertRaises(LeaseFenced):
			run(api, scripted_llm(reply("x")))

	def test_event_batches_split_at_100_with_stable_idempotency_keys(self):
		api = FakeApi()
		ctx = JobContext(job())
		loop = RunLoop(api, ctx)
		for i in range(230):
			loop.emit("tick", i)
		loop.flush()
		self.assertEqual([len(api.events[i : i + 100]) for i in (0, 100, 200)], [100, 100, 30])
		self.assertEqual(api.event_keys, ["RUN-1:1:1", "RUN-1:1:101", "RUN-1:1:201"])

	def test_token_rotation_visible_to_loop(self):
		ctx = JobContext(job())
		ctx.token = "rotated"
		self.assertEqual(ctx.token, "rotated")
