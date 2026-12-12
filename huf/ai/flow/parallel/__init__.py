# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Flow ``parallel`` node and ``foreach`` ``mode: parallel`` (T05-PR2).

* :mod:`~huf.ai.flow.parallel.safety` -- pure: which steps may run on a worker thread, the publish-time checks, the flag.
* :mod:`~huf.ai.flow.parallel.context` -- pure: private per-branch copies of the run context and the ordered merge.
* :mod:`~huf.ai.flow.parallel.executor` -- the node executors (orchestrating thread owns every DB access).
"""
