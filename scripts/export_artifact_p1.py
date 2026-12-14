#!/usr/bin/env python3
"""Exports the P1 artifact to a clean directory, ready to become its own repository.

RULE ZERO - SECRETS NEVER LEAVE. `.env` has `KEY_DEEPSEEK`. This script never copies `.env`
(only `.env.example`), and scans every exported text file for key patterns, aborting if it finds
one - a leak here is public and irreversible, so the scan runs even if it costs time.

Exports only the paper's cells plus the infeasibility measurements the paper cites, instead of
the whole `.cache/`, so the artifact ships exactly what the paper describes. What's left out
isn't hidden: it's in the MANIFEST.

USAGE:  python scripts/export_artifact_p1.py [destination]     (default: ../athena-p1-artifact)
      --dry-run  shows what it would copy, without copying
"""
import glob, json, os, re, shutil, sys, hashlib

DEST = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "../athena-p1-artifact"
DRY = "--dry-run" in sys.argv

EXTRA = {
    "p1_deepseek_aided_local_imdb_raw",
    "p1_llama_aided_local_imdb_raw",
    "p1_qwen_aided_local_schemalink_reaoff",
    "control_monolithic_flash",
}
SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9]{16,})"
    r"|(KEY_[A-Z_]*\s*=\s*['\"]?[A-Za-z0-9\-_]{16,})"
    r"|(api[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9\-_]{16,})",
    re.I)

TREE = [
    ("src", "the pipeline — nodes, backends, S=1 gate"),
    ("scripts", "runner, cell_status, doc/figure/table generators, campaigns"),
    ("queries", "the 21 TPC-DS + 13 JOB queries, verbatim"),
    ("documentation/experiments/final/p1", "the cell docs + README + MANIFEST"),
    ("documentation/article/experimentation_article/figures", "the generated figures (PDF/PNG)"),
]
LOOSE_FILES = ["documentation/fixed_bugs.md", ".env.example", "requirements.txt", "pyproject.toml"]


def paper_cells():
    s = set()
    for d in glob.glob("documentation/experiments/final/p1/*.md"):
        for m in re.findall(r"Cell `([a-z0-9_\-]+)`", open(d, encoding="utf-8", errors="ignore").read()):
            s.add(m)
    return s


def scan_secrets(root):
    """Aborts if it finds a secret. Runs AFTER copying, before declaring success."""
    findings = []
    for dp, _, fs in os.walk(root):
        if "/.git" in dp:
            continue
        for f in fs:
            p = os.path.join(dp, f)
            if os.path.getsize(p) > 5_000_000:
                continue
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            for m in SECRET_RE.finditer(txt):
                findings.append((p, m.group(0)[:28]))
    return findings


def main():
    cells = paper_cells() | EXTRA
    print(f"  destination: {DEST}" + ("  (DRY-RUN)" if DRY else ""))
    print(f"  cells to export: {len(cells)}\n")

    if not DRY:
        if os.path.exists(DEST):
            sys.exit(f"  {DEST} already exists. Remove it or choose another destination — not overwriting.")
        os.makedirs(DEST)

    total = 0
    for rel, desc in TREE:
        if not os.path.isdir(rel):
            print(f"  doesn't exist, skipping: {rel}"); continue
        n = sum(len(f) for _, _, f in os.walk(rel))
        print(f"  {'[dry] ' if DRY else ''}{rel:52} {n:5} files — {desc}")
        total += n
        if not DRY:
            shutil.copytree(rel, os.path.join(DEST, rel),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))

    for f in LOOSE_FILES:
        if os.path.exists(f):
            print(f"  {'[dry] ' if DRY else ''}{f}")
            if not DRY:
                os.makedirs(os.path.join(DEST, os.path.dirname(f)) or DEST, exist_ok=True)
                shutil.copy2(f, os.path.join(DEST, f))

    nf = 0
    for s in sorted(cells):
        src = f".cache/suggestions_{s}"
        if not os.path.isdir(src):
            print(f"  missing store: {s}"); continue
        fs = glob.glob(src + "/*.json"); nf += len(fs)
        if not DRY:
            shutil.copytree(src, os.path.join(DEST, src))
        idx = f".cache/index_{s}"
        if os.path.isdir(idx) and not DRY:
            shutil.copytree(idx, os.path.join(DEST, idx))
    print(f"\n  {'[dry] ' if DRY else ''}stores: {len(cells)} cells · {nf} records")

    if DRY:
        print("\n  (dry-run — nothing was copied)"); return

    print("\n  SECRET SCAN...")
    findings = scan_secrets(DEST)
    if findings:
        print(f"  {len(findings)} OCCURRENCE(S) — ARTIFACT IS NOT SAFE:")
        for p, t in findings[:10]:
            print(f"     {p}: {t}…")
        print(f"  REMOVING {DEST} for safety. Fix and re-export.")
        shutil.rmtree(DEST)
        sys.exit(1)
    print("  no secrets found")

    if os.path.exists(os.path.join(DEST, ".env")):
        sys.exit("  .env ended up in the destination — ABORT and investigate")
    print(f"\n  artifact at {DEST}  ({total} code/doc files + {nf} records)")
    print("  MANUAL NEXT STEP: write the artifact's README (how to reproduce) and `git init`.")


if __name__ == "__main__":
    main()
