#!/usr/bin/env bash
# CLOUD CHAIN — waits for the in-flight C3 pass to finish, then runs CP1 (a 15-run probe that
# decides whether 95 already-measured runs can be reused). C4 (MySQL) is deliberately excluded:
# its index validation falls back to cost estimates instead of EXPLAIN ANALYZE, so running it now
# would produce a cloud-aided MySQL column built on simulated cost, which this project refuses to
# publish. No local cells run here — local only resumes after the cloud is done.
set -u
cd "$(dirname "$0")/../.." || exit 1
LOG=logs/campanhas/cadeia_nuvem_02set.log
log(){ echo "[$(date '+%d/%m %H:%M:%S')] $*" | tee -a "$LOG"; }
O=scripts/campanhas/offpeak.sh
P=scripts/campanhas/p1_cloud.sh

log "###### CLOUD CHAIN 02/09 ######"

if pgrep -f "control_[m]onolithic.sh" >/dev/null; then
  log "1. C3 (2nd pass) in flight — waiting"
  while pgrep -f "control_[m]onolithic.sh" >/dev/null; do sleep 60; done
fi
log "   C3 finished — checking the corpus"
.venv/bin/python scripts/cell_status.py control_monolithic_flash_p1 2>&1 | head -4 | tee -a "$LOG"

log "2. ⭐ CP1 — chat vs flash probe: 5 IMDb/PG queries, changes ONLY the writer"
BENCH=imdb ONLY="32a 7b 10a 1a 17f" bash "$O" bash "$P" qwen deepseek-v4-flash 3
log "   CP1 exit=$?"

log "###### CLOUD CHAIN DONE — the machine is free for LOCAL ######"
log "   next local: L8 (15 queries missing) and then W1 (6 queries from the n=1 pass)."
