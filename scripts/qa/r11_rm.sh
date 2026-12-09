#!/bin/bash
export FBENCH_ROOT=$HOME/rts/frappe PATH=$HOME/rts/bin:$PATH
fbench rm r11f --yes 2>&1 | tail -5
