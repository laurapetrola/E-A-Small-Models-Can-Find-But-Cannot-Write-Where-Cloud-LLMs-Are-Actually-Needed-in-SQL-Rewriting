#!/usr/bin/env bash
# R2-D4 / R2(b) da revisão EDBT 2027 (#266) — controlo da JANELA do escritor local no W2.
# Uso:  bash scripts/campanhas/rev_w2_ctx.sh A    (W2-16k)   ·   bash scripts/campanhas/rev_w2_ctx.sh B   (W2-4k)
#
#   Célula W2: FIND qwen3:8b +think (local, num_ctx 16384 fixo no código) → WRITE qwen3:8b +think (local),
#              SCHEMA_LINKING=on, aided-local, 21 queries TPC-DS (curated + heldout + non-curated) × n=3.
#   Braço A : LOCAL_WRITER_NUM_CTX=16384 · LOCAL_WRITER_NUM_PREDICT=12288 → .cache/suggestions_rev_w2_ctx16k
#   Braço B : LOCAL_WRITER_NUM_CTX=4096  · LOCAL_WRITER_NUM_PREDICT=12288 → .cache/suggestions_rev_w2_ctx4k
#   ⇒ o par A × B isola a JANELA (mesmo teto de geração, mesmo setup, contemporâneos).
#
# ⚠️ Diferenças face ao W2 original (set/2026), a declarar: banco SF20 `tpcds-sf20` :5438 (o original
#    usava o container `tpcds` :5435, que já não existe); gate `full_multiset`; DISCOVERY_MODE=off;
#    teto de geração 12288 (o original não tinha teto ⇒ geração sem limite com context shift);
#    VERIFY_SAMPLE_HASH_TIMEOUT_S=120 (era 60 ⇒ a q1 saía sempre `unverified`); sem ANALYZE (como no 3B).
# ⚠️ No braço B o FIND (16k) e o escritor (4k) usam o MESMO modelo com num_ctx diferente ⇒ o Ollama
#    recarrega o runner a cada troca (como no W2 original). No braço A não recarrega ⇒ a LATÊNCIA de
#    inferência não é comparável entre A e B; cobertura/aceitação/desfechos são.
# ⛔ Guarda de matriz antes de cada braço, lendo o .env que o servidor vai ler. Não mata órfãs: aborta.
set -u
cd "$(dirname "$0")/../.."
ARM="${1:-}"
case "$ARM" in
  A) CTX=16384; STORE=.cache/suggestions_rev_w2_ctx16k; IDX=.cache/index_rev_w2_ctx16k ;;
  B) CTX=4096;  STORE=.cache/suggestions_rev_w2_ctx4k;  IDX=.cache/index_rev_w2_ctx4k ;;
  *) echo "uso: $0 A|B"; exit 2 ;;
esac
NPRED=12288
RUNS=3
PY=".venv/bin/python -u"
SE="$PY scripts/campanhas/setenv.py"
LOG=logs/campanhas/rev_w2_ctx.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

restart_server(){
  for p in $(ps -eo pid,args --no-headers | awk '/[u]vicorn src.main:app/ {print $1}'); do kill "$p" 2>/dev/null; done
  for i in $(seq 1 30); do ps -eo args --no-headers | grep -q "[u]vicorn src.main:app" || break; sleep 1; done
  # o uvicorn fica preso em "Waiting for background tasks" se houver pedido em curso (visto 2×) ⇒ SIGKILL
  for p in $(ps -eo pid,args --no-headers | awk '/[u]vicorn src.main:app/ {print $1}'); do kill -9 "$p" 2>/dev/null; done
  sleep 2
  nohup $PY -m uvicorn src.main:app --port 8000 >>"$LOG.server" 2>&1 &
  for i in $(seq 1 60); do ss -ltn 2>/dev/null | grep -q ':8000' && { log "  server UP"; sleep 2; return 0; }; sleep 1; done
  log "  ⛔ server não subiu"; return 1
}

orfas(){ $PY - <<'EOF'
import sys
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
e=dotenv_values('.env'); bad=[]
for k in ("DB_URI","VERIFY_DB_URI"):
    with create_engine(e[k]).connect() as c:
        rows=c.execute(text("select pid, now()-query_start, left(query,80) from pg_stat_activity "
                            "where state<>'idle' and pid<>pg_backend_pid() and backend_type='client backend' "
                            "and now()-query_start > interval '60 seconds'")).fetchall()
        bad += [f"{k}: pid {r[0]} há {r[1]} — {r[2]!r}" for r in rows]
print("✅ sem órfãs" if not bad else "⛔ ÓRFÃS:\n  "+"\n  ".join(bad)); sys.exit(1 if bad else 0)
EOF
}

guarda(){   # $1 store · $2 num_ctx esperado
  $PY - "$1" "$2" "$NPRED" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, ctx, npred = sys.argv[1], sys.argv[2], sys.argv[3]
esp={"DB_TYPE":"postgres","MODEL_FAMILY":"qwen-reasoning","REASONING":"on","FIND_BACKEND":"local",
     "TWO_AGENT_MODE":"on","RUN_ARM":"aided","WRITER_BACKEND":"local","LOCAL_CODER_MODEL":"qwen3:8b",
     "WRITER_REASONING":"on","SCHEMA_LINKING":"on",
     "LOCAL_WRITER_NUM_CTX":ctx,"LOCAL_WRITER_NUM_PREDICT":npred,"VERIFY_SAMPLE_HASH_TIMEOUT_S":"120",
     "FULL_RESULT_CHECK":"on","DISCOVERY_MODE":"off","DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off",
     "PLAN_HINTS":"off","HW_HINTS":"off","MASKING":"off","APPLY_HEURISTICS":"off","ADHERENCE_GATE":"off",
     "LEARNED_RULES_FILE":"","FIXED_STRATEGY":"","FIXED_STRATEGY_ID":"","FORMALIZER_API_BASE":"",
     "SUGGESTION_STORE_DIR":store}
err=[f"{k}={(e.get(k) or '')!r}≠{v!r}" for k,v in esp.items() if (e.get(k) or "").strip()!=v]
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI não é o SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI não é :5437/tpcds_sf1")
print("✅ MATRIZ OK" if not err else "⛔ MATRIZ DIVERGE: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

# ── pré-requisitos ──────────────────────────────────────────────────────────────────────────
if ps -eo args --no-headers | grep -E "[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|[r]ev_r2_d3[.]sh|[r]ev_r1_sqlstorm[.]sh|[f]ila_|[q]ueue_|[p]1_cloud|[p]1_local" >/dev/null; then
  log "⛔ há outra cadeia a correr — abortando"; exit 3
fi
[ "$(ls queries/curated/TPCDS queries/heldout/TPCDS queries/non-curated/TPCDS | grep -c '[.]json$')" -eq 21 ] \
  || { log "⛔ esperava 21 queries TPC-DS — abortando"; exit 3; }

$SE MODEL_FAMILY=qwen-reasoning REASONING=on FIND_BACKEND=local TWO_AGENT_MODE=on RUN_ARM=aided \
    WRITER_BACKEND=local LOCAL_CODER_MODEL=qwen3:8b WRITER_REASONING=on FORMALIZER_API_BASE= \
    "LOCAL_WRITER_NUM_CTX=$CTX" "LOCAL_WRITER_NUM_PREDICT=$NPRED" VERIFY_SAMPLE_HASH_TIMEOUT_S=120 \
    APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=on \
    DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
    FULL_RESULT_CHECK=on DISCOVERY_MODE=off FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE" "INDEX_SUGGESTION_STORE_DIR=$IDX" >>"$LOG"
guarda "$STORE" "$CTX" | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO (braço $ARM)"; exit 5; }
orfas | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO: órfãs no PG (braço $ARM)"; exit 5; }
# ⛔ NÃO apagar .cache/schema_cache.json (regra do .cache/): o banco é o mesmo do 3B (:5438), sem troca.
restart_server || exit 6
T0=$(date +%s)
log "###### W2 braço $ARM — num_ctx=$CTX num_predict=$NPRED · 21 × n=$RUNS → $STORE ######"
# timeout do cliente 7200 s: pior caso ≈ 3 estratégias × (FIND 450 s + 2 chamadas do escritor ~350 s + execução).
# O run_matrix espera o servidor ficar ocioso antes de cada run (pedido abandonado não corre em paralelo).
$PY scripts/run_matrix.py --runs "$RUNS" --resume --benchmark tpcds --timeout 7200 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "⛔ BRAÇO $ARM INTERROMPIDO — sem '== done:'"; exit 7; }
log "###### W2 braço $ARM — FIM · $(( $(date +%s)-T0 ))s ######"
