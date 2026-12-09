#!/bin/bash
# rts job: run a scripts/qa module function inside the QA site. Usage: r8_exec.sh BENCH OUTFILE module.func
B=$HOME/rts/frappe/benches/$1; cd $B/sites || exit 2
PYTHONPATH=$(dirname "$0") $B/env/bin/python -W ignore $(dirname "$0")/qa_exec.py $1.localhost "$3" '{}' > "$2" 2>&1; echo "exit=$?" >> "$2"
