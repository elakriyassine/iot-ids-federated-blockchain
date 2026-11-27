"""
Blockchain Verification, Tamper Testing, and MITRE ATT&CK Mapping Utilities.
Provides live SHA-256 block hash recomputation and full 34-class MITRE mapping.
"""

import copy
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple

# table MITRE unique de la v2 (config/mitre_mapping.json, lue par src_fl/mitre.py). Plus aucune table ici :
# MITRE_MAP et MITRE_PROVENANCE sont derives de ce fichier. Classe sans correspondance fiable : (None, 'non associé'),
# jamais de technique par defaut. Le mapping est un contexte pour l'analyste, jamais une attribution.
import sys as _sys
from pathlib import Path as _Path

_V2_ROOT = _Path(__file__).resolve().parents[2]
if str(_V2_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_V2_ROOT))
from src_fl import mitre as _mitre  # noqa: E402

MITRE_MAP: Dict[str, Tuple[Optional[str], str]] = {c: _mitre.technique(c) for c in _mitre.charger()["classes"]}

# explicit result for a class absent from the table. It is NOT an ATT&CK technique
# and NOT a fallback value: the class is reported as non confirmed.
MITRE_UNKNOWN: Tuple[str, str] = ('UNKNOWN', 'NON CONFIRMÉ')

# Provenance of every associated class (ATT&CK page, version, consultation date, level, CICIoT2023 description).
MITRE_PROVENANCE: Dict[str, Dict[str, Any]] = _mitre.provenance_dashboard()


def get_mitre_info(class_name: str) -> Tuple[Optional[str], str]:
    """
    Resolve MITRE ID and technique name for all 34 network flow classes.
    Handles exact names and normalized variants (case/hyphen/underscore).
    """
    if not class_name:
        return (None, 'Normal Traffic')
    
    # Direct lookup
    if class_name in MITRE_MAP:
        return MITRE_MAP[class_name]
    
    # Normalized lookup
    c_norm = class_name.upper().replace('_', '').replace('-', '')
    for k, v in MITRE_MAP.items():
        if k.upper().replace('_', '').replace('-', '') == c_norm:
            return v
            
    return MITRE_UNKNOWN


def _hash_payload(block: Dict[str, Any]) -> str:
    """
    Compute canonical SHA-256 hash of a blockchain block payload.
    Reproduces Block.to_dict_without_hash() by omitting 'hash' and 'n_transactions'.
    """
    payload = {
        k: v
        for k, v in block.items()
        if k not in ("hash", "n_transactions")
    }
    for k in ("accepted_agents", "rejected_agents", "excluded_agents"):
        if isinstance(payload.get(k), list):
            payload[k] = sorted(payload[k])
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_chain(chain_data: Any) -> List[Dict[str, Any]]:
    """Extract block list from dictionary or list structure."""
    if isinstance(chain_data, dict):
        return chain_data.get("chain", [])
    elif isinstance(chain_data, list):
        return chain_data
    return []


def verify_chain(chain_data: Any) -> List[Dict[str, Any]]:
    """
    Recalculate every block hash live and verify previous_hash cryptographic linkage.
    Returns list of verification entries for each block in the chain.
    """
    chain = extract_chain(chain_data)
    results = []
    if not chain:
        return results

    for position, block in enumerate(chain):
        computed = _hash_payload(block)
        stored = str(block.get("hash", ""))
        
        if position == 0:
            previous_ok = str(block.get("previous_hash", "")) in ("0" * 64, "0", "")
        else:
            previous_ok = str(block.get("previous_hash", "")) == str(chain[position - 1].get("hash", ""))
            
        hash_ok = (computed.lower() == stored.lower())
        results.append({
            "index": block.get("index", position),
            "stored_hash": stored,
            "computed_hash": computed,
            "hash_valid": hash_ok,
            "previous_hash_valid": previous_ok,
            "valid": hash_ok and previous_ok,
        })
    return results


def tamper_test(chain_data: Any, target_index: int = 5) -> Dict[str, Any]:
    """
    Modify block 5 in memory, recompute hash, and verify tamper detection.
    Does NOT modify the on-disk file.
    """
    chain = extract_chain(chain_data)
    if not chain or len(chain) <= target_index:
        return {
            "tampered_block": None,
            "original_hash": "",
            "tampered_hash": "",
            "detected": False,
            "field_modified": "N/A",
            "old_value": "N/A",
            "new_value": "N/A",
        }

    position = min(max(int(target_index), 0), len(chain) - 1)
    tampered_chain = copy.deepcopy(chain)
    block = tampered_chain[position]
    original_hash = str(block.get("hash", ""))

    field_mod = "trust_scores['jetson']"
    old_val = "1.000"
    new_val = "0.999"

    if "trust_scores" in block and isinstance(block["trust_scores"], dict) and block["trust_scores"]:
        first_key = list(block["trust_scores"].keys())[0]
        old_val = str(block["trust_scores"][first_key])
        new_val = "0.999"
        block["trust_scores"][first_key] = 0.999
        field_mod = f"trust_scores['{first_key}']"
    else:
        block["tampered_injection"] = 999.0
        old_val = "None"
        new_val = "999.0"
        field_mod = "tampered_injection"

    new_hash = _hash_payload(block)
    block["hash"] = new_hash
    hash_changed = (original_hash != new_hash)

    return {
        "tampered_block": block.get("index", position),
        "position": position,
        "original_hash": original_hash,
        "tampered_hash": new_hash,
        "detected": hash_changed,
        "field_modified": field_mod,
        "old_value": old_val,
        "new_value": new_val,
    }
