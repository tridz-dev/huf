cd /home/ubuntu/rts/frappe/benches/qa/apps/huf/frontend || exit 1
git log --oneline -1
ls node_modules >/dev/null 2>&1 && echo nm || echo nonm
/home/ubuntu/rts/bin/yarn vitest run src/components/agent/try src/components/builder 2>&1 | tail -15
/home/ubuntu/rts/bin/yarn tsc -b 2>&1 | tail -5; echo tsc=$?
