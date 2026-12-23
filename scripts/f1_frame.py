"""Frame F1 — the SINGLE exclusion/reclassification mechanism consumed by the P1 scripts.

Reads `documentation/experiments/revision_edbt27/f1_exclusions.json` (built by
`build_f1_exclusions.py` from `final_metrics_snapshot.json`). No script keeps its own list: all of
them go through this module, so tables, figures and text come from the SAME base.

Effects (active frame, default F1):
  - `excluded(path)`     -> the land stops being a land: `outcome()` returns "excluded" and
                            `accepted()` returns False. The run still counts as a run (denominators,
                            T1 and mech_f do not change).
  - `reclassified(path)` -> the land no longer counts as full scale (`full_scale()` is False).
  - Precedence: exclusion > reclassification (AL q25 is in both lists; excluded, it has no scale).

Frame selection: environment variable `P1_FRAME` = `F1` (default) · `F2` (F1 + C4 q5) ·
`base` (no exclusions: reproduces the pre-revalidation numbers, 487 lands, for auditing).

The manifest's keys are in Portuguese (data, byte-identical to the harness copy):
`regras` = rules, `excluir` = exclude, `reclassificar_sf1` = reclassify as SF1-dependent,
`controles_q25_sf1` = q25 control lands on SF1.
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "documentation", "experiments", "revision_edbt27", "f1_exclusions.json")
FRAME = os.environ.get("P1_FRAME", "F1")
assert FRAME in ("F1", "F2", "base"), f"invalid P1_FRAME: {FRAME}"


def key(path: str) -> str:
    """Normalizes any run path to the manifest form: `.cache/suggestions_X/file.json`."""
    p = os.path.normpath(os.path.abspath(os.path.join(ROOT, path) if not os.path.isabs(path) else path))
    return os.path.relpath(p, ROOT)


def _load():
    m = json.load(open(MANIFEST))
    if FRAME == "base":
        return m, set(), set(), set()
    rule = m["regras"][FRAME]
    excl = {key(x["run_file"]) for k in rule["excluir"] for x in m[k]}
    recl = {key(x["run_file"]) for k in rule["reclassificar_sf1"] for x in m[k]} - excl
    ctrl = {key(x["run_file"]) for x in m["controles_q25_sf1"]}
    return m, excl, recl, ctrl


MAN, EXCLUDED, RECLASSIFIED, CONTROLS_EXCL = _load()


def excluded(path: str | None) -> bool:
    return bool(path) and key(path) in EXCLUDED


def reclassified(path: str | None) -> bool:
    return bool(path) and key(path) in RECLASSIFIED


def outcome(r: dict, path: str | None) -> str | None:
    """EFFECTIVE outcome in the active frame: an excluded land becomes `excluded` (stays in the denominator)."""
    o = r.get("outcome")
    if o == "rewrite_correct" and excluded(path):
        return "excluded"
    return o


def accepted(r: dict, path: str | None) -> bool:
    return outcome(r, path) == "rewrite_correct"


def full_scale(r: dict, ds: str, path: str | None = None) -> bool:
    """Land adjudicated AND timed on the complete instance (rule T7) + pre-logging reclassification.

    - IMDb: ALWAYS full scale (in the JOB cells `VERIFY_DB_URI` is the same `DB_URI`).
    - TPC-DS: no `original_floor_ms`, no `float_sensitive_sf1_only`, no `perf_scale == "SF1"`
      (in `metrics.execution_time`) AND not in the manifest list `pre_logging_para_sf1`.
    """
    if ds == "IMDb":
        return True
    if reclassified(path):
        return False
    e = ((r.get("metrics") or {}).get("execution_time") or {}) or {}
    return (not e.get("original_floor_ms") and not r.get("float_sensitive_sf1_only")
            and e.get("perf_scale") != "SF1")


def control_excluded(path: str | None) -> bool:
    """December controls (uninformed writer): a q25 land on SF1 is vacuous and does not count."""
    return FRAME != "base" and bool(path) and key(path) in CONTROLS_EXCL


def describe() -> str:
    return (f"frame {FRAME}: {len(EXCLUDED)} lands excluded, {len(RECLASSIFIED)} reclassified "
            f"to SF1 (manifest {os.path.relpath(MANIFEST, ROOT)})")
