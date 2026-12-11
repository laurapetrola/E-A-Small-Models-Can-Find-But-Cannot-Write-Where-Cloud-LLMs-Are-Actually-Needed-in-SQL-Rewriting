#!/usr/bin/env bash
# Passo 3B da revisão EDBT 2027 (#266) — R1-R1/W2/D2: generalização com SQLStorm v1.0.
# 40 queries × n=3 × 2 braços = 240 runs (decisão da usuária, 04/12: n=3 mantém a regra do projeto e
# permite reportar COBERTURA por query, comparável à do P1).
#
#   Braço Aided-Cloud : FIND qwen3:8b +think (local) → WRITE deepseek-v4-flash, T=0   (= célula C1)
#   Braço Raw         : qwen3:8b +think, um agente só (acha E escreve)                (= célula raw do qwen)
#
# ⛔ PRÉ-REQUISITOS (a cadeia recusa sem eles):
#   1. o Passo 2 fechou ("opção (b) — FIM" no log dele) e nenhuma outra cadeia corre;
#   2. `sqlstorm_prepare.py --db-filter` e `--emit` já correram ⇒ 40 ficheiros em queries/sqlstorm/TPCDS/
#      que batem, um a um, com a `selecao` do manifesto.
#
# ⭐ ORDEM DOS BRAÇOS: Aided primeiro. É o único que gasta API; um problema de saldo/chave/endpoint
#    aparece nas primeiras horas, não depois de ~20 h de Raw.
#
# ⛔ A guarda de matriz corre ANTES DE CADA BRAÇO, lendo o .env que o servidor vai ler (lição de 04/09:
#    uma cadeia órfã reescreveu o .env e a célula mediu-se sob a matriz errada).
# ⛔ DISCOVERY_MODE=off desde o início (eixo de índice desligado — correction.md §20, item 6).
# ⛔ FIXED_STRATEGY tem de estar VAZIO: o Passo 2 usou-o; se ficasse, o Aided mediria o σ genérico.
set -u
# ⛔ 05/12 ~18:30: timeout do cliente 2400 → 3600 s e espera de ociosidade do servidor no run_matrix
#    (pedido abandonado continuava a correr em paralelo). Ver step3 §5, emenda de 05/12.
cd "$(dirname "$0")/../.."
PY=".venv/bin/python -u"
SE="$PY scripts/campanhas/setenv.py"
LOG=logs/campanhas/rev_r1_sqlstorm.log
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

QDIR=sqlstorm
NQ=40
RUNS=3
MANIFEST=documentation/experiments/revision_edbt27/sqlstorm_tpcds_candidates.json
STORE_AIDED=.cache/suggestions_rev_r1_sqlstorm_aided
STORE_RAW=.cache/suggestions_rev_r1_sqlstorm_raw
SALDO_MIN=3      # US$ — abaixo disto o Aided nem começa (a T6 deu 0,03–0,13/run ⇒ 120 runs ≤ ~US$ 8 no pior caso)

saldo(){ $PY - <<'EOF'
from dotenv import dotenv_values; import httpx
k=(dotenv_values('.env').get('KEY_DEEPSEEK') or '').strip()      # ⛔ só esta chave, só para a DeepSeek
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

# ⛔ queries órfãs no PG competem por CPU e destroem a medição (23/08: 38 runs perdidas). O
#    kill_orphans.sh antigo só olha :5435/:5436/:5437 com a senha do container — não cobre o :5438.
#    Aqui NÃO se mata nada: aborta-se e a decisão fica com a usuária.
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

guarda(){   # $1 = store esperado · $2 = aided | raw
  $PY - "$1" "$2" <<'EOF'
import sys
from dotenv import dotenv_values
e=dotenv_values('.env'); store, braco = sys.argv[1], sys.argv[2]
comum={"DB_TYPE":"postgres","MODEL_FAMILY":"qwen-reasoning","REASONING":"on","FIND_BACKEND":"local",
       "FULL_RESULT_CHECK":"on","DISCOVERY_MODE":"off","DISABLE_SEMANTIC_CACHE":"on","STRATEGY_CACHE":"off",
       "PLAN_HINTS":"off","HW_HINTS":"off","MASKING":"off","SCHEMA_LINKING":"off","APPLY_HEURISTICS":"off",
       "ADHERENCE_GATE":"off","LEARNED_RULES_FILE":"","FIXED_STRATEGY":"","FIXED_STRATEGY_ID":"",
       "SUGGESTION_STORE_DIR":store}
if braco=="aided":
    comum.update({"TWO_AGENT_MODE":"on","RUN_ARM":"aided","WRITER_BACKEND":"cloud",
                  "CLOUD_CODER_MODEL":"deepseek-v4-flash","CLOUD_CODER_API_BASE":"https://api.deepseek.com",
                  "CLOUD_CODER_API_KEY_VAR":"KEY_DEEPSEEK","CLOUD_CODER_TEMPERATURE":"0","WRITER_REASONING":"on"})
else:
    comum.update({"TWO_AGENT_MODE":"off","RUN_ARM":"raw","WRITER_BACKEND":"local"})
err=[f"{k}={(e.get(k) or '')!r}≠{v!r}" for k,v in comum.items() if (e.get(k) or "").strip()!=v]
if not (e.get("DB_URI") or "").endswith(":5438/tpcds"): err.append("DB_URI não é o SF20 :5438/tpcds")
if not (e.get("VERIFY_DB_URI") or "").endswith(":5437/tpcds_sf1"): err.append("VERIFY_DB_URI não é :5437/tpcds_sf1")
print("✅ MATRIZ OK" if not err else "⛔ MATRIZ DIVERGE: "+"; ".join(err)); sys.exit(1 if err else 0)
EOF
}

conferir_queries(){   # as 40 da pasta = as 40 da `selecao`, com o MESMO SQL
  $PY - "$MANIFEST" "$QDIR" "$NQ" <<'EOF'
import json, glob, os, sys
man, qdir, nq = json.load(open(sys.argv[1])), sys.argv[2], int(sys.argv[3])
sel=(man.get("selecao") or {}).get("queries") or []
esperadas={f"ss_{q['query'].removesuffix('.sql')}" for q in sel}
na_pasta={os.path.basename(f)[:-5] for f in glob.glob(f"queries/{qdir}/TPCDS/*.json")}
err=[]
if len(sel)!=nq: err.append(f"selecao tem {len(sel)} ≠ {nq}")
if esperadas!=na_pasta: err.append(f"pasta ≠ selecao (só na pasta: {sorted(na_pasta-esperadas)[:3]}, só na selecao: {sorted(esperadas-na_pasta)[:3]})")
for q in sel:
    f=f"queries/{qdir}/TPCDS/ss_{q['query'].removesuffix('.sql')}.json"
    src=open(f"external/sqlstorm/v1.0/tpcds/queries/{q['query']}").read().strip().rstrip(";").strip()
    if os.path.exists(f) and json.load(open(f))["sql"]!=src: err.append(f"{f}: SQL difere do upstream")
print(f"✅ {len(na_pasta)} queries conferem com o manifesto" if not err else "⛔ QUERIES: "+"; ".join(err))
sys.exit(1 if err else 0)
EOF
}

# ── pré-requisitos ──────────────────────────────────────────────────────────────────────────
if ps -eo args --no-headers | grep -E "[r]un_matrix[.]py|[r]un_fixed_strategy_arm[.]py|[r]ev_r2_d3[.]sh|[f]ila_|[q]ueue_|[p]1_cloud|[p]1_local" >/dev/null; then
  log "⛔ há outra cadeia a correr — abortando ANTES de gastar"; exit 3
fi
grep -q "opção (b) — FIM" logs/campanhas/rev_r2_d3.log 2>/dev/null || { log "⛔ o Passo 2 não fechou — abortando"; exit 3; }
conferir_queries | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO: queries"; exit 4; }

B0=$(saldo); T0=$(date +%s)
log "###### R1 SQLStorm (3B) — início · ${NQ} queries × n=${RUNS} × 2 braços · saldo US\$ $B0 ######"
awk -v b="$B0" -v m="$SALDO_MIN" 'BEGIN{exit !(b+0 >= m+0)}' || { log "⛔ saldo US\$ $B0 < US\$ $SALDO_MIN — abortando"; exit 4; }

# ── BRAÇO AIDED-CLOUD ───────────────────────────────────────────────────────────────────────
$SE MODEL_FAMILY=qwen-reasoning REASONING=on FIND_BACKEND=local TWO_AGENT_MODE=on RUN_ARM=aided \
    WRITER_BACKEND=cloud CLOUD_CODER_MODEL=deepseek-v4-flash CLOUD_CODER_API_BASE=https://api.deepseek.com \
    CLOUD_CODER_API_KEY_VAR=KEY_DEEPSEEK CLOUD_CODER_TEMPERATURE=0 WRITER_REASONING=on CLOUD_CODER_REASONING_EFFORT= \
    APPLY_HEURISTICS=off PLAN_HINTS=off HW_HINTS=off MASKING=off SCHEMA_LINKING=off \
    DISABLE_SEMANTIC_CACHE=on STRATEGY_CACHE=off ADHERENCE_GATE=off LEARNED_RULES_FILE= \
    FULL_RESULT_CHECK=on DISCOVERY_MODE=off FIXED_STRATEGY= FIXED_STRATEGY_ID= \
    "SUGGESTION_STORE_DIR=$STORE_AIDED" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r1_sqlstorm_aided >>"$LOG"
guarda "$STORE_AIDED" aided | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO ANTES DE GASTAR (Aided)"; exit 5; }
orfas | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO: órfãs no PG (Aided)"; exit 5; }
restart_server || exit 6
TA0=$(date +%s)
log "### BRAÇO AIDED-CLOUD — ${NQ} × n=${RUNS} → $STORE_AIDED ###"
$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs "$QDIR" --benchmark tpcds --timeout 3600 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "⛔ AIDED INTERROMPIDO — sem '== done:'"; exit 7; }
BA=$(saldo); log "### AIDED DONE · $(( $(date +%s)-TA0 ))s · saldo US\$ $BA ###"

# ── BRAÇO RAW ───────────────────────────────────────────────────────────────────────────────
$SE TWO_AGENT_MODE=off RUN_ARM=raw WRITER_BACKEND=local \
    "SUGGESTION_STORE_DIR=$STORE_RAW" INDEX_SUGGESTION_STORE_DIR=.cache/index_rev_r1_sqlstorm_raw >>"$LOG"
guarda "$STORE_RAW" raw | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO (Raw)"; exit 8; }
orfas | tee -a "$LOG"; [ "${PIPESTATUS[0]}" -eq 0 ] || { log "⛔ ABORTANDO: órfãs no PG (Raw)"; exit 8; }
restart_server || exit 9
TR0=$(date +%s)
log "### BRAÇO RAW — ${NQ} × n=${RUNS} → $STORE_RAW ###"
$PY scripts/run_matrix.py --runs "$RUNS" --resume --dirs "$QDIR" --benchmark tpcds --timeout 3600 >>"$LOG" 2>&1
grep -q "== done:" <(tail -5 "$LOG") || { log "⛔ RAW INTERROMPIDO — sem '== done:'"; exit 10; }
log "### RAW DONE · $(( $(date +%s)-TR0 ))s ###"

BF=$(saldo)
log "###### R1 SQLStorm (3B) — FIM · $(( $(date +%s)-T0 ))s · saldo US\$ $B0 → $BF ######"
