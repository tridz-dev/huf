from huf.ai.tools.registry_defs.params import p as _p

CODE_EXECUTION_TOOLS = [
	{
		"tool_name": "run_python",
		"description": (
			"Execute sandboxed Python code inside a restricted subprocess. "
			"Requires the agent to have code execution enabled and an Execution Profile selected."
		),
		"function_path": "huf.ai.tools.code_execution.run_python",
		"category": "Code Execution",
		"parameters": [
			_p("code", required=True, description="Python source code to execute"),
		],
	},
]
