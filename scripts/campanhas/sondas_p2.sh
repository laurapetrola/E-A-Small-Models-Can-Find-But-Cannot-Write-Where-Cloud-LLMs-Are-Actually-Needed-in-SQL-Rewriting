#!/usr/bin/env bash
# P2 PROBES — two cheap checks before spending the full campaign: 0a (plan ON x OFF on q69/q28)
# and 0b (writer check across q7/q27/q63/q1, both tiers, with q1 as control). Every `flash` run
# lands in the same store the later cells A/A2/B/B2 use, so nothing here is wasted.
set -u
cd "/home/laurapetrola/projects/Athena-2.0" || exit 1
F=scripts/campanhas/final_battery.sh
run(){ echo "### $*"; bash "$F" "$@" || echo "### FAILED: $*"; }

run deepseek-v4-flash workload postgres none on "--only q69" on
run deepseek-v4-flash workload postgres none on "--only q69" off
run deepseek-v4-flash fresh    postgres none on "--only q28" on
run deepseek-v4-flash fresh    postgres none on "--only q28" off
run deepseek-v4-flash workload postgres none on "--only q7 q27 q63 q1" on
# pro leg intentionally disabled: deepseek-v4-pro has been retired and now silently aliases to
# flash, so this would measure flash twice while believing it measured pro.
# run deepseek-v4-pro   workload postgres none on "--only q7 q27 q63 q1" on
echo "### PROBES COMPLETE"
