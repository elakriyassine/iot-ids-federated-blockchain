"""SHA-256 of the protected results (acceptance criterion 3): hashes before the first live run, compared after.

    python -B demo_lab/tests/empreintes_fix12.py --ecrire      (once, refuses to overwrite docs/EMPREINTES_FIX12.json)
    python -B demo_lab/tests/empreintes_fix12.py               (compares the files with the manifest)

Allow-list of folders and name prefixes (NB04, NB07 v2, Docker v2 runs, anchored reports, LLM v2, NB09 v2, XAI-1000, runs and contracts of
the Docker v2 runs); files with a forbidden name are never opened. Only the manifest is written.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "EMPREINTES_FIX12.json"
TREES = ("results/byzantin_v2", "results/byzantin_v2_linux", "results/xai_1000", "results/llm_v2",
         "docker/output/run_1att_bruit_gaussien_r1", "docker/output/run_2att_collusion_r1",
         "docker/output/run_1att_sign_flip_r1")
PREFIXES = {"results/metrics": ("04_", "07v2_", "fix3_", "fix4_", "fix4c_", "09v2_"),
            "results/figures": ("04_", "07v2_", "fix4_", "fix4c_", "09v2_")}
FILES = ("models/main_model.pth", "config/modele_demo.json", "config/llm_v2_provenance.json",
         "docker/besu/contracts/FLTrustRegistry.sol")
REFUSED = re.compile(r"(?i)(^report_|attempt\d|^events_hist|^09_|\.k[e]y$|^\.e[n]v)")


def protected_files() -> list:
    found = [ROOT / rel for rel in FILES]
    for rel in TREES:
        found += [p for p in (ROOT / rel).rglob("*") if p.is_file()]
    for rel, prefixes in PREFIXES.items():
        found += [p for p in (ROOT / rel).iterdir() if p.is_file() and p.name.startswith(prefixes)]
    return sorted(p for p in found if not REFUSED.search(p.name))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def compute() -> dict:
    return {p.relative_to(ROOT).as_posix(): sha256(p) for p in protected_files()}


def differences(expected: dict, current: dict) -> dict:
    """{changed, missing, added}: relative paths; all empty = identical."""
    return {"changed": sorted(k for k in expected if k in current and current[k] != expected[k]),
            "missing": sorted(k for k in expected if k not in current),
            "added": sorted(k for k in current if k not in expected)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ecrire", action="store_true")
    ap.add_argument("--manifeste", default=str(MANIFEST), help="manifest to compare with (tests)")
    args = ap.parse_args()
    if args.ecrire:
        if MANIFEST.exists():
            print(f"REFUSED: {MANIFEST.name} already exists, never overwritten")
            return 1
        current = compute()
        MANIFEST.write_text(json.dumps(current, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{len(current)} files hashed -> {MANIFEST.name}")
        return 0
    diff = differences(json.loads(Path(args.manifeste).read_text(encoding="utf-8")), compute())
    for kind, paths in diff.items():
        print(f"{kind}: {len(paths)}", *paths[:20], sep="\n  " if paths else " ")
    return 1 if any(diff.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
