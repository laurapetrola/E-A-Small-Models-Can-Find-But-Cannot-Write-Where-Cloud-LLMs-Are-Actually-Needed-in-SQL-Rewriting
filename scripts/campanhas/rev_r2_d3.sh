#!/usr/bin/env bash
# R2-D3 / R2-R2 (revisão EDBT 2027, #266) — opção (b): Braço A (σ genérico) e, LOGO A SEGUIR, Braço B
# (σ real da C1), na MESMA janela contínua: mesmo endpoint, mesma carga de máquina, mesmo SGBD.
#
# ⛔ A guarda de matriz corre ANTES DE CADA BRAÇO, lendo o .env que o servidor vai ler. A causa-raiz
#    histórica das matrizes erradas foi uma cadeia órfã a reescrever o .env — e o resultado SAI, parece
#    válido, e está medido contra a célula errada.
set -u
cd "$(dirname "$0")/../.."
PY=".venv/bin/python -u"
SE="$PY scripts/campanhas/setenv.py"
LOG=logs/campanhas/rev_r2_d3.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

GENERIC="Analyze the input SQL query and rewrite it into a semantically equivalent query that improves execution latency on the target relational engine while preserving exact multiset results."
STORE_A=.cache/suggestions_rev_r2_uninformed_flash
STORE_B=.cache/suggestions_rev_r2_paired_c1_flash

saldo(){ $PY - <<'EOF'
from dotenv import dotenv_values; import httpx
k=(dotenv_values('.env').get('KEY_DEEPSEEK') or '').strip()
d=httpx.get('https://api.deepseek.com/user/balance',headers={'Authorization':'Bearer '+k},timeout=20).json()
print([b['total_balance'] for b in d['balance_infos'] if b['currency']=='USD'][0])
EOF
}

restart_server(){
  for p in $(ps -eo pid,args --no-headers | grep "[u]vicorn src.main:app" | awk '{print $1}'); do kill "$p" 2>/dev/null; done
  sleep 3
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  ⛔ server não subiu"; return 1
}

guarda(){   # $1 = store esperado · $2 = "generic" | "none" (FIXED_STRATEGY esperado)
  $PY - "$1" "$2" "$GENERIC" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, modo, gen = sys.argv[1], sys.argv[2], sys.argv[3]
esp={"DB_TYPE":"postgres","WRITER_BACKEND":"cloud","CLOUD_CODER_MODEL":"deepseek-v4-flash",
     "CLOUD_CODER_API_BASE":"https://api.deepseek.com","CLOUD_CODER_API_KEY_VAR":"KEY_DEEPSEEK",
     "CLOUD_CODER_TEMPERATURE":"0","TWO_AGENT_MODE":"on","RUN_ARM":"aided","FULL_RESULT_CHECK":"on",
     "DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off","PLAN_HINTS":"off","HW_HINTS":"off",
     "MASKING":"off","SCHEMA_LINKING":"off","APPLY_HEURISTICS":"off","SUGGESTION_STORE_DIR":store,
     # ⛔ 04/12 19:32 — eixo de índice DESLIGADO nos dois braços: corria DEPOIS da adjudicação e, numa
     #    geração local com raciocínio, passava dos 40 min do cliente ⇒ a run inteira virava timeout
     #    de socket e a reescrita já adjudicada perdia-se. Ver correction.md §20.
     "DISCOVERY_MODE":"off"}
err=[f"{k}={e.get(k)!r}≠{v!r}" for k,v in esp.items() if (e.get(k) or "")!=v]
fs=(e.get("FIXED_STRATEGY") or "").strip()
if modo=="generic" and fs!=gen: err.append("FIXED_STRATEGY não é o genérico")
if modo=="none" and fs: err.append("FIXED_STRATEGY devia estar VAZIO no Braço B")
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI não é o SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI não é :5437/tpcds_sf1")
print("✅ MATRIZ OK" if not err else "⛔ MATRIZ DIVERGE: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

# processos concorrentes que podem reescrever o .env
if ps -eo args --no-headers | grep -E "[r]un_matrix|[q]ueue_|[f]ila_|[p]1_cloud|[r]un_fixed_strategy" >/dev/null; then
  log "⛔ há outra cadeia a correr — abortando ANTES de gastar"; exit 3
fi

B0=$(saldo); T0=$(date +%s)
log "###### R2-D3 opção (b) — início · saldo US\$ $B0 ######"

# ── BRAÇO A — σ genérico ───────────────────────────────────────────────────────────────────
$SE "FIXED_STRATEGY=$GENERIC" FIXED_STRATEGY_ID=GENERIC_BASELINE \
    "SUGGESTION_STORE_DIR=$STORE_A" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2_uninformed_flash >>"$LOG"
guarda "$STORE_A" generic | tee -a "$LOG" || { log "⛔ ABORTANDO ANTES DE GASTAR (Braço A)"; exit 4; }
restart_server || exit 5
TA0=$(date +%s)
log "### BRAÇO A — 21 queries × n=3 (store limpo; dry-run em quarentena) ###"
$PY scripts/run_matrix.py --runs 3 --resume --dirs curated heldout non-curated >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "⛔ BRAÇO A INTERROMPIDO — sem '== done:'"; exit 6; }
BA=$(saldo); log "### BRAÇO A DONE · $(( $(date +%s)-TA0 ))s · saldo US\$ $BA ###"

# ── BRAÇO B — σ real da C1, por pedido ─────────────────────────────────────────────────────
$SE FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE_B" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r2_paired_c1_flash >>"$LOG"
guarda "$STORE_B" none | tee -a "$LOG" || { log "⛔ ABORTANDO ANTES DE GASTAR (Braço B)"; exit 7; }
restart_server || exit 8
TB0=$(date +%s)
log "### BRAÇO B — 63 pares (q, k) com σ da C1 ###"
$PY scripts/run_fixed_strategy_arm.py >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "⛔ BRAÇO B INTERROMPIDO — sem '== done:'"; exit 9; }
BB=$(saldo); log "### BRAÇO B DONE · $(( $(date +%s)-TB0 ))s · saldo US\$ $BB ###"

log "###### R2-D3 opção (b) — FIM · $(( $(date +%s)-T0 ))s · saldo US\$ $B0 → $BB ######"
