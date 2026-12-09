#!/bin/bash
S=$(cd "$(dirname "$0")" && pwd); B=$HOME/rts/frappe/benches/r11f; cd $B/sites || exit 2
PYTHONPATH=$S $B/env/bin/python -W ignore $S/qa_exec.py r11f.localhost r8_proc.run '{"stage": "graphs"}' 2>&1 | rg 'R8::|Error|exit' | cut -c1-2500
