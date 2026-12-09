#!/bin/bash
# Round 13 cancel-leftovers: run the real-DB modules on a bound site. Usage: r13_cl_tests.sh BENCH
BENCH=${1:-r13cl}
export FBENCH_ROOT=$HOME/rts/frappe PATH=$HOME/rts/bin:$PATH
cd "$FBENCH_ROOT/benches/$BENCH" || exit 2
mkdir -p logs
for m in huf.ai.tests.test_cancel_approve_realdb huf.ai.tests.test_cancel_parked_approvals huf.ai.external.tests.test_capability_gateway huf.ai.tests.test_tool_confirmation huf.ai.tests.test_tool_confirmation_sweeper_and_agent_scope huf.ai.tests.test_tool_confirmation_e2e huf.ai.tests.test_async_bridge_context; do
  echo "=== $m"
  bench --site "$BENCH.localhost" run-tests --app huf --module "$m" > "/tmp/$BENCH-$m.log" 2>&1
  echo "exit=$?"
  TAILN=60; [ "$m" = huf.ai.tests.test_cancel_approve_realdb ] && TAILN=220
  grep -Ev "distutils|frozen|Remainder|<string>" "/tmp/$BENCH-$m.log" | tail -${TAILN:-60}
done
