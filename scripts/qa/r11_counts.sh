#!/bin/bash
cd $HOME/rts/wt/20261209-final4/r11-live4/out-py || exit 2
for f in *.log; do echo "$f :: $(grep -E '^(Ran [0-9]+ tests?|OK|FAILED)' $f | tr '\n' ' ')"; done
