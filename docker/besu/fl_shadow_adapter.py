"""
FL-Chain-MAS Blockchain Shadow Mode Integration Adapter.

This module provides the non-blocking shadow integration adapter between the
Federated Learning Multi-Agent System (FL-Chain-MAS) and Hyperledger Besu QBFT.

CORE ARCHITECTURAL PRINCIPLES (SHADOW MODE):
1. ZERO COUPLING / NON-BLOCKING:
   The blockchain layer operates strictly as a passive audit recorder.
   Any blockchain latency, RPC timeout, or transaction failure is caught, logged,
   and handled gracefully. It NEVER blocks, delays, or crashes the authoritative
   FL/MAS execution (local training, Redis exchange, cross-evaluation, voting,
   trimmed aggregation, and SPADE agent behaviors).

2. OFF-CHAIN PRIVACY PRESERVATION:
   Raw model weights (state_dicts), gradients, training batches, datasets, SHAP
   explanations, LLM summaries, and agent memory NEVER touch the blockchain.
   Only deterministic cryptographic SHA-256 hashes and categorical vote decisions
   are submitted to Besu.

3. DETERMINISTIC HASHING:
   Ensures bit-for-bit reproducible SHA-256 fingerprints across heterogeneous
   worker environments (CPU/GPU, architecture, endianness) by sorting dictionary
   keys, enforcing CPU contiguity, and reading IEEE-754 binary streams.

4. STRUCTURED OBSERVABILITY & PFE METRICS:
   Every shadow transaction is recorded in structured JSONL format and in-memory
   metrics collectors for academic evaluation (gas consumption, latency overhead,
   throughput, and consensus equivalence).
"""

import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from web3 import Web3

# Safe PyTorch import
try:
    import torch
    HAS_TORCH = True
except ImportError:
    torch = None
    HAS_TORCH = False

# Support execution from docker/besu or repository root
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Garde d'ecriture de la v2 (config/paths.py) cote hote ; absente dans les conteneurs (/shared/blockchain).
_V2_ROOT = BASE_DIR.parent.parent
if (_V2_ROOT / "config" / "paths.py").is_file():
    if str(_V2_ROOT) not in sys.path:
        sys.path.insert(0, str(_V2_ROOT))
    from config.paths import assert_inside_v2
else:
    def assert_inside_v2(path):
        return path

try:
    from .blockchain_bridge import (
        BesuFLBridge,
        RoundPhase,
        VoteDecision,
        normalize_bytes32,
    )
except (ImportError, ValueError):
    from blockchain_bridge import (
        BesuFLBridge,
        RoundPhase,
        VoteDecision,
        normalize_bytes32,
    )

logger = logging.getLogger("FLBlockchainShadowAdapter")


# =============================================================================
# DETERMINISTIC CRYPTOGRAPHIC HASHING UTILITIES
# =============================================================================

def compute_bytes_hash(data: Union[bytes, bytearray, memoryview]) -> str:
    """
    Compute a deterministic SHA-256 hex digest for raw binary data.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")
    return hashlib.sha256(data).hexdigest()


def compute_file_hash(file_path: Union[str, Path], chunk_size: int = 65536) -> str:
    """
    Compute a deterministic SHA-256 hex digest for a file on disk.
    Reads in fixed binary chunks of 64KB to maintain minimal memory footprint.
    """
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Model file not found for hashing: {path}")

    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_state_dict_hash(state_dict: Dict[str, Any]) -> str:
    """
    Compute a deterministic SHA-256 hex digest for a PyTorch model state_dict.

    Deterministic Guarantees:
    1. Keys are sorted lexicographically (`sorted(state_dict.keys())`) to prevent
       non-deterministic dictionary iteration across Python versions.
    2. Tensors are detached, moved to CPU, and forced contiguous in memory
       (`.detach().cpu().contiguous()`) to ensure identical stride layout.
    3. Parameter names, dtypes, and shapes are explicitly encoded into the digest
       stream before the raw tensor data to eliminate collision vulnerabilities.
    4. Tensor contents are converted to raw IEEE-754 bytes via `.numpy().tobytes()`.
    5. This implementation is 100% bitwise compatible with the existing `model_state_hash`
       used across `docker/agent/agent.py` and `docker/aggregator/aggregator.py`.
    """
    if not isinstance(state_dict, dict):
        raise TypeError(f"Expected state_dict dictionary, got {type(state_dict).__name__}")

    digest = hashlib.sha256()
    for key in sorted(state_dict.keys()):
        val = state_dict[key]
        digest.update(key.encode("utf-8"))

        if HAS_TORCH and isinstance(val, torch.Tensor):
            tensor = val.detach().cpu().contiguous()
            digest.update(str(tensor.dtype).encode("ascii"))
            digest.update(str(tuple(tensor.shape)).encode("ascii"))
            digest.update(tensor.numpy().tobytes())
        elif hasattr(val, "tobytes"):  # NumPy array or buffer
            digest.update(str(val.dtype).encode("ascii"))
            digest.update(str(val.shape).encode("ascii"))
            digest.update(val.tobytes())
        elif isinstance(val, (bytes, bytearray)):
            digest.update(bytes(val))
        else:
            # Fallback for scalar parameter or structured metadata
            digest.update(str(val).encode("utf-8"))

    return digest.hexdigest()


def compute_model_hash(model_or_path: Any) -> str:
    """
    Polymorphic dispatcher for computing deterministic SHA-256 model hashes.
    Accepts:
      - PyTorch nn.Module instance
      - PyTorch state_dict (dictionary of tensors)
      - File path string or Path object pointing to a saved model (.pth/.pt)
      - Pre-computed 64-character hex string
      - Raw bytes or bytearray
    """
    if isinstance(model_or_path, str):
        cleaned = model_or_path.strip()
        if cleaned.startswith("0x") or cleaned.startswith("0X"):
            raw_hex = cleaned[2:]
        else:
            raw_hex = cleaned
        # Already a 64-character hex SHA-256 string
        if len(raw_hex) == 64:
            try:
                int(raw_hex, 16)
                return raw_hex.lower()
            except ValueError:
                pass
        # Path string pointing to an existing file
        if os.path.exists(cleaned):
            return compute_file_hash(cleaned)
        raise ValueError(f"String input is neither a valid 64-char hex hash nor an existing file path: {model_or_path[:32]}...")

    if isinstance(model_or_path, Path):
        if model_or_path.is_file():
            return compute_file_hash(model_or_path)
        raise FileNotFoundError(f"Model path does not exist: {model_or_path}")

    if isinstance(model_or_path, dict):
        return compute_state_dict_hash(model_or_path)

    if HAS_TORCH and isinstance(model_or_path, torch.nn.Module):
        return compute_state_dict_hash(model_or_path.state_dict())

    if hasattr(model_or_path, "state_dict") and callable(getattr(model_or_path, "state_dict")):
        return compute_state_dict_hash(model_or_path.state_dict())

    if isinstance(model_or_path, (bytes, bytearray, memoryview)):
        return compute_bytes_hash(model_or_path)

    raise TypeError(f"Unsupported model type for cryptographic hashing: {type(model_or_path).__name__}")


# =============================================================================
# VOTE MAPPING UTILITIES
# =============================================================================

def map_fl_decision_to_vote(decision: Union[str, int, bool, VoteDecision]) -> VoteDecision:
    """
    Explicitly map an off-chain FL/MAS decision to the on-chain Solidity VoteDecision enum.

    Mapping Rules (Strict Alignment with FLTrustRegistry.sol):
      - ACCEPT (1)   <- "ACCEPT", "ACCEPTED", True, 1, VoteDecision.ACCEPT
      - REJECT (2)   <- "REJECT", "REJECTED", False, 2, VoteDecision.REJECT
      - ABSTAIN (3)  <- "ABSTAIN", 3, VoteDecision.ABSTAIN
      - NONE (0)     <- "NONE", None, 0, VoteDecision.NONE
    """
    if isinstance(decision, VoteDecision):
        return decision

    if isinstance(decision, bool):
        return VoteDecision.ACCEPT if decision else VoteDecision.REJECT

    if isinstance(decision, int):
        if decision in (0, 1, 2, 3):
            return VoteDecision(decision)
        logger.warning(f"Unknown integer vote decision {decision}, falling back to ABSTAIN (3).")
        return VoteDecision.ABSTAIN

    if isinstance(decision, str):
        clean = decision.strip().upper()
        if clean in ("ACCEPT", "ACCEPTED"):
            return VoteDecision.ACCEPT
        if clean in ("REJECT", "REJECTED"):
            return VoteDecision.REJECT
        if clean in ("ABSTAIN", "ABSTAINED"):
            return VoteDecision.ABSTAIN
        if clean in ("NONE", "EMPTY", ""):
            return VoteDecision.NONE
        logger.warning(f"Unrecognized vote string '{decision}', defaulting to ABSTAIN (3).")
        return VoteDecision.ABSTAIN

    logger.warning(f"Unknown vote decision type '{type(decision).__name__}', defaulting to ABSTAIN (3).")
    return VoteDecision.ABSTAIN


# =============================================================================
# METRICS TRACKER
# =============================================================================

class ShadowMetricsTracker:
    """
    Thread-safe in-memory performance and reliability tracker for PFE evaluation.
    Tracks latency, gas consumption, throughput, and error rates per round.
    """

    def __init__(self):
        self.total_transactions: int = 0
        self.successful_transactions: int = 0
        self.failed_transactions: int = 0
        self.total_gas_used: int = 0
        self.total_latency_ms: float = 0.0
        self.hashes_registered: int = 0
        self.votes_registered: int = 0
        self.rounds: Dict[int, Dict[str, Any]] = {}

    def _ensure_round(self, round_id: int) -> Dict[str, Any]:
        if round_id not in self.rounds:
            self.rounds[round_id] = {
                "round_id": round_id,
                "tx_count": 0,
                "successful_tx": 0,
                "failed_tx": 0,
                "gas_used": 0,
                "total_latency_ms": 0.0,
                "latencies_ms": [],
                "hashes_registered": 0,
                "votes_registered": 0,
                "start_voting_tx": 0,
                "finalize_voting_tx": 0,
                "register_global_tx": 0,
                "finalize_round_tx": 0,
                "block_numbers": [],
                "errors": [],
                "active_participants": [],
                "expected_votes": 0,
                "actual_votes": 0,
                "global_model_hash": None,
                "canonical_merkle_root": None,
                "trust_vector": {},
                "exclusion_set": [],
            }
        return self.rounds[round_id]

    def record_event(
        self,
        round_id: int,
        event_type: str,
        latency_ms: float,
        gas_used: int = 0,
        block_number: Optional[int] = None,
        success: bool = True,
        error: Optional[str] = None,
    ) -> None:
        self.total_transactions += 1
        self.total_latency_ms += latency_ms

        r_data = self._ensure_round(round_id)
        r_data["tx_count"] += 1
        r_data["total_latency_ms"] += latency_ms
        r_data["latencies_ms"].append(latency_ms)

        if success:
            self.successful_transactions += 1
            self.total_gas_used += gas_used
            r_data["successful_tx"] += 1
            r_data["gas_used"] += gas_used
            if block_number is not None:
                r_data["block_numbers"].append(block_number)

            if event_type == "submit_model_hash":
                self.hashes_registered += 1
                r_data["hashes_registered"] += 1
            elif event_type == "submit_vote":
                self.votes_registered += 1
                r_data["votes_registered"] += 1
            elif event_type == "start_voting":
                r_data["start_voting_tx"] += 1
            elif event_type == "finalize_voting":
                r_data["finalize_voting_tx"] += 1
            elif event_type == "register_global_model_hash":
                r_data["register_global_tx"] += 1
            elif event_type == "finalize_round":
                r_data["finalize_round_tx"] += 1
        else:
            self.failed_transactions += 1
            r_data["failed_tx"] += 1
            if error:
                r_data["errors"].append({"event": event_type, "error": error})

    def get_round_summary(self, round_id: int) -> Dict[str, Any]:
        r = self.rounds.get(round_id)
        if not r:
            return {"round_id": round_id, "status": "no_events"}

        latencies = r["latencies_ms"]
        avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
        min_lat = min(latencies) if latencies else 0.0
        max_lat = max(latencies) if latencies else 0.0

        return {
            "round_id": round_id,
            "tx_count": r["tx_count"],
            "successful_tx": r["successful_tx"],
            "failed_tx": r["failed_tx"],
            "gas_used": r["gas_used"],
            "avg_latency_ms": round(avg_lat, 2),
            "min_latency_ms": round(min_lat, 2),
            "max_latency_ms": round(max_lat, 2),
            "total_latency_ms": round(r["total_latency_ms"], 2),
            "hashes_registered": r["hashes_registered"],
            "votes_registered": r["votes_registered"],
            "start_voting_tx": r.get("start_voting_tx", 0),
            "finalize_voting_tx": r.get("finalize_voting_tx", 0),
            "register_global_tx": r.get("register_global_tx", 0),
            "finalize_round_tx": r.get("finalize_round_tx", 0),
            "active_participants": r.get("active_participants", []),
            "expected_votes": r.get("expected_votes", 0),
            "actual_votes": r.get("actual_votes", 0),
            "global_model_hash": r.get("global_model_hash"),
            "canonical_merkle_root": r.get("canonical_merkle_root"),
            "trust_vector": r.get("trust_vector", {}),
            "exclusion_set": r.get("exclusion_set", []),
            "block_span": [min(r["block_numbers"]), max(r["block_numbers"])] if r["block_numbers"] else [],
            "error_count": len(r["errors"]),
        }

    def get_global_summary(self) -> Dict[str, Any]:
        avg_lat = (
            self.total_latency_ms / self.total_transactions
            if self.total_transactions > 0
            else 0.0
        )
        return {
            "total_rounds": len(self.rounds),
            "total_transactions": self.total_transactions,
            "successful_transactions": self.successful_transactions,
            "failed_transactions": self.failed_transactions,
            "success_rate": round(
                (self.successful_transactions / self.total_transactions * 100.0)
                if self.total_transactions > 0
                else 0.0,
                2,
            ),
            "total_gas_used": self.total_gas_used,
            "total_latency_ms": round(self.total_latency_ms, 2),
            "avg_tx_latency_ms": round(avg_lat, 2),
            "hashes_registered": self.hashes_registered,
            "votes_registered": self.votes_registered,
        }

    def export_json(self, file_path: Union[str, Path]) -> None:
        target = Path(file_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        export_payload = {
            "global_metrics": self.get_global_summary(),
            "rounds": {r_id: self.get_round_summary(r_id) for r_id in sorted(self.rounds.keys())},
            "exported_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(target, "w", encoding="utf-8") as f:
            json.dump(export_payload, f, indent=2, sort_keys=True)


# =============================================================================
# MAIN SHADOW INTEGRATION ADAPTER
# =============================================================================

class FLBlockchainShadowAdapter:
    """
    Non-blocking Shadow Mode Integration Adapter between FL-Chain-MAS and Besu.

    Provides high-level lifecycle hooks for the FL protocol:
      - on_round_started(round_id)
      - on_local_model_ready(agent_name, round_id, model_or_path)
      - on_voting_started(round_id)
      - on_vote_decided(voter_name, candidate_name, round_id, decision)
      - on_voting_completed(round_id)
      - on_global_model_ready(round_id, global_model_or_path, merkle_root)
      - on_round_completed(round_id)
    """

    def __init__(
        self,
        bridge: Optional[BesuFLBridge] = None,
        rpc_url: Optional[str] = None,
        contract_address: Optional[str] = None,
        contract_abi: Optional[List[Dict[str, Any]]] = None,
        log_file_path: Optional[Union[str, Path]] = None,
        metrics_file_path: Optional[Union[str, Path]] = None,
        enabled: Optional[bool] = None,
        redis_client: Optional[Any] = None,
    ):
        if enabled is not None:
            self.enabled = enabled
        else:
            self.enabled = os.getenv("BLOCKCHAIN_SHADOW_ENABLED", "false").lower() in ("true", "1", "yes")

        self.bridge: Optional[BesuFLBridge] = None
        self.is_connected: bool = False
        self.redis_client = redis_client

        # Resolve paths
        self.base_dir = BASE_DIR
        repo_root = self.base_dir.parent.parent
        # FL_SHADOW_RESULTS_DIR : dossier temporaire des tests (jamais results/ suivi par git)
        results_dir = Path(os.getenv("FL_SHADOW_RESULTS_DIR") or repo_root / "results")

        if log_file_path:
            self.log_file = Path(log_file_path)
        else:
            self.log_file = results_dir / "blockchain_shadow_events.jsonl"

        if metrics_file_path:
            self.metrics_file = Path(metrics_file_path)
        else:
            self.metrics_file = results_dir / "metrics" / "blockchain_pfe_metrics.json"

        # Initialize metrics tracker
        self.metrics = ShadowMetricsTracker()

        # Round-local in-memory caches (isolated per round, cleaned up upon round completion)
        self._cached_global_hashes: Dict[int, str] = {}
        self._global_hash_registered: Dict[int, bool] = {}
        self._voting_started: Dict[int, bool] = {}
        self._votes_submitted: Dict[Tuple[int, str, str], bool] = {}
        self._voting_finalized: Dict[int, bool] = {}

        # Blockchain synchronization state guard (Phase G)
        self._desynchronized: bool = False
        self._desync_round: Optional[int] = None
        self._desync_reason: Optional[str] = None

        # Configurable synchronization timeouts (seconds) (Phase D, E, F & Section L)
        try:
            self.round_open_timeout_s = float(
                os.getenv("BESU_ROUND_OPEN_TIMEOUT_S", "120.0")
            )
        except (ValueError, TypeError):
            self.round_open_timeout_s = 120.0

        try:
            self.previous_round_finalized_timeout_s = float(
                os.getenv("BESU_PREVIOUS_ROUND_FINALIZED_TIMEOUT_S", "120.0")
            )
        except (ValueError, TypeError):
            self.previous_round_finalized_timeout_s = 120.0

        try:
            self.hash_ready_timeout_s = float(
                os.getenv("BESU_MODEL_HASH_TIMEOUT_S", os.getenv("BESU_HASH_READY_TIMEOUT_S", "180.0"))
            )
        except (ValueError, TypeError):
            self.hash_ready_timeout_s = 180.0

        try:
            self.vote_phase_timeout_s = float(
                os.getenv("BESU_VOTING_PHASE_TIMEOUT_S", os.getenv("BESU_VOTE_PHASE_TIMEOUT_S", "180.0"))
            )
        except (ValueError, TypeError):
            self.vote_phase_timeout_s = 180.0

        try:
            self.vote_finalize_timeout_s = float(
                os.getenv("BESU_VOTE_FINALIZE_TIMEOUT_S", "240.0")
            )
        except (ValueError, TypeError):
            self.vote_finalize_timeout_s = 240.0

        self.require_pristine_start = os.getenv("BESU_REQUIRE_PRISTINE_START", "false").lower() in ("true", "1", "yes")
        self.strict_run = os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes")
        self._pristine_verified: bool = False

        # Initialize bridge safely (never crashes caller even if node is down)
        if self.enabled:
            self._init_bridge(bridge, rpc_url, contract_address, contract_abi)
        else:
            logger.info("[ShadowAdapter] Initialized in DISABLED state.")

    def _init_bridge(
        self,
        bridge: Optional[BesuFLBridge],
        rpc_url: Optional[str],
        contract_address: Optional[str],
        contract_abi: Optional[List[Dict[str, Any]]],
    ) -> None:
        """Safely connect or bind BesuFLBridge without raising exceptions."""
        try:
            if bridge is not None:
                self.bridge = bridge
            else:
                kwargs = {}
                if rpc_url:
                    kwargs["rpc_url"] = rpc_url
                if contract_address:
                    kwargs["contract_address"] = contract_address
                if contract_abi:
                    kwargs["contract_abi"] = contract_abi
                self.bridge = BesuFLBridge(**kwargs)

            self.is_connected = bool(self.bridge and self.bridge.is_connected())
            if self.is_connected:
                expected_contract = os.getenv("BESU_EXPECTED_CONTRACT_ADDRESS")
                if expected_contract:
                    resolved_contract = self.bridge.get_contract_address()
                    expected_checksum = Web3.to_checksum_address(expected_contract)
                    resolved_checksum = Web3.to_checksum_address(resolved_contract)
                    if expected_checksum != resolved_checksum:
                        error_msg = (
                            f"[ShadowAdapter] FATAL: Contract address safety mismatch! "
                            f"Bridge resolved {resolved_checksum}, but BESU_EXPECTED_CONTRACT_ADDRESS is {expected_checksum}."
                        )
                        logger.critical(error_msg)
                        self.bridge = None
                        self.is_connected = False
                        raise ValueError(error_msg)

                logger.info(
                    f"[ShadowAdapter] Connected to Besu (Chain ID: {self.bridge.get_chain_id()}, "
                    f"Contract: {self.bridge.get_contract_address()})"
                )
            else:
                logger.warning("[ShadowAdapter] Besu connection test failed. Running in degraded shadow mode.")
        except Exception as exc:
            self.bridge = None
            self.is_connected = False
            logger.error(
                f"[ShadowAdapter] BesuFLBridge initialization failed: {exc}. "
                "Running in offline shadow mode (non-blocking)."
            )

    # -------------------------------------------------------------------------
    # STRUCTURED EVENT LOGGING (OBSERVABILITY)
    # -------------------------------------------------------------------------

    def _log_event(
        self,
        round_id: int,
        event_type: str,
        agent: Optional[str],
        blockchain_ok: bool,
        latency_ms: float,
        tx_hash: Optional[str] = None,
        block_number: Optional[int] = None,
        gas_used: int = 0,
        error: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Append a structured event entry to the shadow JSONL log.
        Guarantees that private keys are NEVER logged.
        """
        # Update in-memory metrics
        self.metrics.record_event(
            round_id=round_id,
            event_type=event_type,
            latency_ms=latency_ms,
            gas_used=gas_used,
            block_number=block_number,
            success=blockchain_ok,
            error=error,
        )

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "round_id": round_id,
            "event_type": event_type,
            "agent": agent,
            "blockchain_ok": blockchain_ok,
            "latency_ms": round(latency_ms, 2),
            "transaction_hash": tx_hash,
            "block_number": block_number,
            "gas_used": gas_used,
            "error": error,
            "details": details or {},
        }

        try:
            assert_inside_v2(self.log_file)
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as io_err:
            logger.error(f"[ShadowAdapter] Failed to append event log: {io_err}")

    def _get_redis(self) -> Optional[Any]:
        """Lazily obtain Redis client for cluster-wide status checks."""
        if not self.enabled or getattr(self, "_redis_disabled", False):
            return None
        if self.redis_client is not None:
            return self.redis_client
        host = os.getenv("REDIS_HOST")
        if not host:
            self._redis_disabled = True
            return None
        try:
            import redis
            port = int(os.getenv("REDIS_PORT", "6379"))
            client = redis.Redis(
                host=host,
                port=port,
                socket_timeout=1.0,
                socket_connect_timeout=1.0,
            )
            client.ping()
            self.redis_client = client
            return self.redis_client
        except Exception as err:
            logger.debug(f"[ShadowAdapter] Unable to connect to Redis for shared state: {err}")
            self._redis_disabled = True
            return None

    @property
    def is_desynchronized(self) -> bool:
        """Check if blockchain lifecycle desynchronization guard is active locally or cluster-wide."""
        if self._desynchronized:
            return True
        if not self.enabled:
            return False
        r = self._get_redis()
        if r is not None:
            try:
                val = r.get("blockchain:status:writes_disabled")
                if val:
                    is_disabled = val.decode().lower() in ("true", "1") if isinstance(val, bytes) else str(val).lower() in ("true", "1")
                    if is_disabled:
                        self._desynchronized = True
                        reason_val = r.get("blockchain:status:writes_disabled_reason")
                        self._desync_reason = reason_val.decode() if isinstance(reason_val, bytes) else str(reason_val or "Cluster-wide writes disabled flag set in Redis")
                        return True
            except Exception as err:
                logger.debug(f"[ShadowAdapter] Error checking cluster-wide writes_disabled in Redis: {err}")
        return False

    def _set_round_blockchain_status(self, round_id: int, status: str) -> None:
        """Publish authoritative round-scoped blockchain status to Redis (Section D & G)."""
        r = self._get_redis()
        if r is not None:
            try:
                r.set(f"round:{round_id}:blockchain_status", status)
                if status == "FINALIZED":
                    r.set(f"round:{round_id}:blockchain_open", "0")
                elif status == "HASH_SUBMISSION":
                    r.set(f"round:{round_id}:blockchain_open", "1")
                elif status == "FAILED":
                    r.set(f"round:{round_id}:blockchain_open", "0")
                    r.set("blockchain:status:writes_disabled", "true")
            except Exception as err:
                logger.debug(f"[ShadowAdapter] Failed to set round status in Redis: {err}")

    def _get_round_blockchain_status(self, round_id: int) -> Optional[str]:
        """Fetch round-scoped blockchain status from Redis if available."""
        r = self._get_redis()
        if r is not None:
            try:
                val = r.get(f"round:{round_id}:blockchain_status")
                if val is not None:
                    return val.decode() if isinstance(val, bytes) else str(val)
            except Exception as err:
                logger.debug(f"[ShadowAdapter] Failed to get round status from Redis: {err}")
        return None

    def _mark_desynchronized(self, round_id: int, reason: str = "") -> None:
        """
        Mark blockchain lifecycle as DESYNCHRONIZED for this run.
        Publishes shared state to Redis so all other nodes suppress future on-chain writes.
        Disables future state-changing blockchain transactions while allowing
        off-chain FL to continue unhindered (or halting cleanly in strict-run mode).
        """
        if not self._desynchronized:
            self._desynchronized = True
            self._desync_round = round_id
            self._desync_reason = reason
            logger.warning(
                f"[BLOCKCHAIN-SHADOW] blockchain lifecycle desynchronized at round {round_id}; "
                f"future on-chain writes disabled for this run; off-chain FL continues. Reason: {reason}"
            )
            if self.enabled:
                r = self._get_redis()
                if r is not None:
                    try:
                        r.set(f"round:{round_id}:blockchain_status", "FAILED")
                        r.set(f"round:{round_id}:blockchain_open", "0")
                        r.set("blockchain:status:writes_disabled", "true")
                        r.set("blockchain:status:writes_disabled_reason", str(reason))
                        r.set("blockchain:status:writes_disabled_round", str(round_id))
                    except Exception as err:
                        logger.debug(f"[ShadowAdapter] Failed to publish shared disable flag to Redis: {err}")

            if getattr(self, "strict_run", False):
                err = f"[BESU_SHADOW_STRICT_RUN] Fatal lifecycle desynchronization at round {round_id}: {reason}"
                logger.critical(err)
                raise RuntimeError(err)

    def verify_pristine_state(self) -> None:
        """
        Verify that the contract is pristine before starting a fresh 10-round experiment.
        Deduplicated via self._pristine_verified flag (Phase O).
        Must satisfy all conditions:
        - contract currentRound == 0
        - roundPhase(1) == NOT_STARTED (0)
        - roundActiveCount(1) == 0
        - roundExpectedVoteCount(1) == 0
        - roundVoteCount(1) == 0
        - roundGlobalModelHash(1) == bytes32(0)
        - roundMerkleRoot(1) == bytes32(0)
        For all 5 agents:
        - isRegistered == true
        - trustScore == 1000
        - isExcluded == false
        Aggregator address from contract must match configured/canonical aggregator:
        0xd14a753ACd7A9B6A6d08AF65F3668B8d4AcCce51
        If any check fails:
        Raises RuntimeError with details and prevents any transaction from being sent.
        """
        if getattr(self, "_pristine_verified", False):
            return

        if not self.bridge:
            raise RuntimeError("[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (bridge not connected)")

        curr_round = self.bridge.get_current_round()
        if curr_round != 0:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (currentRound={curr_round}, expected 0)"
            )

        r1_phase = self.bridge.get_round_phase(1)
        if r1_phase != RoundPhase.NOT_STARTED.value:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundPhase(1)={r1_phase}, expected 0)"
            )

        r1_active = self.bridge.get_round_active_agent_count(1)
        if r1_active != 0:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundActiveCount(1)={r1_active}, expected 0)"
            )

        r1_exp_votes = self.bridge.get_round_expected_vote_count(1)
        if r1_exp_votes != 0:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundExpectedVoteCount(1)={r1_exp_votes}, expected 0)"
            )

        r1_votes = self.bridge.get_round_vote_count(1)
        if r1_votes != 0:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundVoteCount(1)={r1_votes}, expected 0)"
            )

        r1_ghash = self.bridge.get_round_global_model_hash(1)
        if r1_ghash != b"\x00" * 32:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundGlobalModelHash(1)={r1_ghash.hex()}, expected zero bytes32)"
            )

        r1_mroot = self.bridge.get_round_merkle_root(1)
        if r1_mroot != b"\x00" * 32:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (roundMerkleRoot(1)={r1_mroot.hex()}, expected zero bytes32)"
            )

        canonical_agg = "0xd14a753ACd7A9B6A6d08AF65F3668B8d4AcCce51".lower()
        onchain_agg = self.bridge.get_aggregator_address().lower()
        if onchain_agg != canonical_agg:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (aggregator mismatch: {onchain_agg} != {canonical_agg})"
            )

        reg_agents = self.bridge.get_registered_agents()
        if len(reg_agents) != 5:
            raise RuntimeError(
                f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (expected 5 agents, found {len(reg_agents)})"
            )

        for ag in reg_agents:
            name = ag.get("name", "")
            if not ag.get("is_registered", False):
                raise RuntimeError(
                    f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (agent {name} isRegistered=False)"
                )
            if ag.get("trust", 0) != 1000:
                raise RuntimeError(
                    f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (agent {name} trustScore={ag.get('trust')}, expected 1000)"
                )
            if ag.get("is_excluded", False):
                raise RuntimeError(
                    f"[BLOCKCHAIN-SHADOW] FINAL RUN ABORTED: contract is not pristine (agent {name} isExcluded=True)"
                )

        self._pristine_verified = True
        logger.info("[ShadowAdapter] Pristine contract check PASSED: contract is brand-new and ready for fresh 10-round run.")

    # -------------------------------------------------------------------------
    # HIGH-LEVEL LIFECYCLE HOOKS
    # -------------------------------------------------------------------------

    def on_round_started(self, round_id: int) -> Dict[str, Any]:
        """
        Hook: An FL round has started.
        Action: Aggregator opens the round on-chain (openRound -> HASH_SUBMISSION).
        Authoritative Source: FL/MAS loop / SPADE FLTrainBehaviour.
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_round_started for round {round_id}: blockchain desynchronized")
            return self._fallback_result("open_round", round_id, "aggregator", "Blockchain lifecycle desynchronized; writes disabled")

        if not self.enabled or not self.bridge:
            return self._fallback_result("open_round", round_id, "aggregator", "Shadow adapter disabled or offline")

        # Guard: Pristine contract check for Round 1
        if round_id == 1 and getattr(self, "require_pristine_start", False):
            self.verify_pristine_state()

        # State Machine Guard (Section F): For N > 1, round N-1 must be FINALIZED
        if round_id > 1:
            logger.info(
                f"[ShadowAdapter] Verifying round {round_id - 1} is FINALIZED before openRound({round_id}) "
                f"(timeout: {self.previous_round_finalized_timeout_s}s)..."
            )
            t_prev_start = time.perf_counter()
            prev_finalized = False
            prev_phase_val = -1
            while (time.perf_counter() - t_prev_start) < self.previous_round_finalized_timeout_s:
                try:
                    prev_phase = self.bridge.get_round_phase(round_id - 1)
                    prev_phase_val = prev_phase.value if hasattr(prev_phase, "value") else prev_phase
                    if prev_phase_val == RoundPhase.FINALIZED.value:
                        prev_finalized = True
                        break
                except Exception as e:
                    logger.debug(f"[ShadowAdapter] Phase check error before openRound({round_id}): {e}")
                time.sleep(0.5)

            if not prev_finalized:
                error_msg = (
                    f"Lifecycle invariant violation: round {round_id - 1} remained unfinalized "
                    f"(phase {prev_phase_val}) after {self.previous_round_finalized_timeout_s}s timeout. "
                    f"openRound({round_id}) aborted."
                )
                logger.error(f"[ShadowAdapter] {error_msg}")
                self._mark_desynchronized(round_id, error_msg)
                return self._fallback_result("open_round", round_id, "aggregator", error_msg)

        t0 = time.perf_counter()
        try:
            res = self.bridge.open_round(round_id)
            latency_ms = (time.perf_counter() - t0) * 1000.0

            # State Confirmation Guard (Section C): Verify on-chain currentRound and roundPhase
            confirmed_open = False
            try:
                onchain_round = self.bridge.get_current_round()
                onchain_phase = self.bridge.get_round_phase(round_id)
                phase_val = onchain_phase.value if hasattr(onchain_phase, "value") else onchain_phase
                if onchain_round == round_id and phase_val == RoundPhase.HASH_SUBMISSION.value:
                    confirmed_open = True
            except Exception as verify_err:
                logger.warning(f"[ShadowAdapter] Post-openRound state verification error: {verify_err}")

            if not confirmed_open:
                error_msg = (
                    f"Post-openRound verification failed for round {round_id}: "
                    f"currentRound={self.bridge.get_current_round()}, phase={self.bridge.get_round_phase(round_id)}"
                )
                logger.error(f"[ShadowAdapter] {error_msg}")
                self._mark_desynchronized(round_id, error_msg)
                return self._fallback_result("open_round", round_id, "aggregator", error_msg)

            # Publish Redis barrier flag and status (Section D & G)
            self._set_round_blockchain_status(round_id, "HASH_SUBMISSION")

            self._log_event(
                round_id=round_id,
                event_type="open_round",
                agent="aggregator",
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"confirmed_on_chain": True},
            )
            return {
                "blockchain_ok": True,
                "event": "open_round",
                "round": round_id,
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
                "confirmed_on_chain": True,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            logger.warning(f"[ShadowAdapter] on_round_started failed for round {round_id}: {error_msg}")
            self._mark_desynchronized(round_id, f"openRound failed: {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="open_round",
                agent="aggregator",
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
            )
            return {
                "blockchain_ok": False,
                "event": "open_round",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_local_model_ready(
        self,
        agent_name: str,
        round_id: int,
        model_or_path: Any,
    ) -> Dict[str, Any]:
        """
        Hook: An agent has finished local training and its model is ready.
        Action: Compute SHA-256 hash off-chain, then submit hash on-chain (submitModelHash).
        Authoritative Source: agent.py `make_publish_update_fn` / `trainer.train_local`.
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_local_model_ready for {agent_name} r{round_id}: blockchain desynchronized")
            return self._fallback_result(
                "submit_model_hash",
                round_id,
                agent_name,
                "Blockchain lifecycle desynchronized; writes disabled",
            )

        # Step A: Compute deterministic SHA-256 hash OFF-CHAIN
        try:
            model_hash = compute_model_hash(model_or_path)
        except Exception as hash_err:
            error_msg = f"Off-chain model hashing failed: {hash_err}"
            logger.error(f"[ShadowAdapter] {error_msg}")
            return {
                "blockchain_ok": False,
                "event": "submit_model_hash",
                "round": round_id,
                "agent": agent_name,
                "error": error_msg,
            }

        if not self.enabled or not self.bridge:
            return self._fallback_result(
                "submit_model_hash",
                round_id,
                agent_name,
                "Shadow adapter disabled or offline",
                details={"model_hash": model_hash},
            )

        # Guard: Check if round is NOT_STARTED (with bounded wait for openRound confirmation - Section C)
        try:
            t_wait_start = time.perf_counter()
            confirmed_hash_phase = False
            last_phase_val = -1

            while (time.perf_counter() - t_wait_start) < self.round_open_timeout_s:
                if self.is_desynchronized:
                    break
                try:
                    try:
                        onchain_cur_round = self.bridge.get_current_round()
                        if isinstance(onchain_cur_round, (int, float)) and onchain_cur_round < round_id:
                            time.sleep(0.5)
                            continue
                    except Exception:
                        pass

                    raw_phase = self.bridge.get_round_phase(round_id)
                    last_phase_val = raw_phase.value if hasattr(raw_phase, "value") else raw_phase
                    if last_phase_val == RoundPhase.HASH_SUBMISSION.value:
                        confirmed_hash_phase = True
                        break
                    elif last_phase_val > RoundPhase.HASH_SUBMISSION.value:
                        # Already beyond hash submission phase
                        break
                except Exception as read_err:
                    logger.debug(f"[ShadowAdapter] Error reading roundPhase in on_local_model_ready: {read_err}")
                time.sleep(0.5)

            if not confirmed_hash_phase:
                if last_phase_val == RoundPhase.NOT_STARTED.value or last_phase_val == -1:
                    err = f"Round {round_id} remained NOT_STARTED on-chain after {self.round_open_timeout_s}s timeout."
                    logger.warning(f"[ShadowAdapter] {err}")
                    self._mark_desynchronized(round_id, err)
                    return self._fallback_result(
                        "submit_model_hash",
                        round_id,
                        agent_name,
                        err,
                        details={"model_hash": model_hash},
                    )
                else:
                    err = f"Round {round_id} reached unexpected phase {last_phase_val} (expected HASH_SUBMISSION)."
                    logger.warning(f"[ShadowAdapter] {err}")
                    self._mark_desynchronized(round_id, err)
                    return self._fallback_result(
                        "submit_model_hash",
                        round_id,
                        agent_name,
                        err,
                        details={"model_hash": model_hash},
                    )
        except Exception as phase_err:
            logger.debug(f"[ShadowAdapter] Error checking roundPhase in on_local_model_ready: {phase_err}")

        # Step B: Submit only the hash on-chain
        t0 = time.perf_counter()
        try:
            res = self.bridge.submit_model_hash(agent_name, round_id, model_hash)
            latency_ms = (time.perf_counter() - t0) * 1000.0

            # Section E: State confirmation on-chain
            is_confirmed = False
            try:
                is_confirmed = self.bridge.has_submitted_hash(round_id, agent_name)
            except Exception as ver_err:
                logger.debug(f"[ShadowAdapter] Error verifying hasSubmittedHash: {ver_err}")

            if not is_confirmed:
                err_msg = f"submitModelHash receipt received but hasSubmittedHash is False on-chain for {agent_name} r{round_id}"
                logger.warning(f"[ShadowAdapter] {err_msg}")
                self._mark_desynchronized(round_id, err_msg)
                return self._fallback_result(
                    "submit_model_hash",
                    round_id,
                    agent_name,
                    err_msg,
                    details={"model_hash": model_hash},
                )

            self._log_event(
                round_id=round_id,
                event_type="submit_model_hash",
                agent=agent_name,
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"model_hash": model_hash, "confirmed_on_chain": True},
            )
            return {
                "blockchain_ok": True,
                "event": "submit_model_hash",
                "round": round_id,
                "agent": agent_name,
                "model_hash": model_hash,
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
                "confirmed_on_chain": True,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            logger.warning(f"[ShadowAdapter] on_local_model_ready failed for {agent_name} r{round_id}: {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="submit_model_hash",
                agent=agent_name,
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
                details={"model_hash": model_hash},
            )
            return {
                "blockchain_ok": False,
                "event": "submit_model_hash",
                "round": round_id,
                "agent": agent_name,
                "model_hash": model_hash,
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_voting_started(
        self,
        round_id: int,
        expected_agents: Optional[List[str]] = None,
        timeout_s: Optional[float] = None,
        poll_interval_s: float = 1.0,
    ) -> Dict[str, Any]:
        """
        Hook: All active agents have published their model updates on Redis.
        Action: Aggregator transitions round from HASH_SUBMISSION to VOTING.
        
        SYNCHRONIZATION GUARD:
        startVotingPhase is sent ONLY after every expected active agent has its
        model hash confirmed on-chain in contract storage (hasSubmittedHash == True).
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_voting_started for round {round_id}: blockchain desynchronized")
            return self._fallback_result("start_voting", round_id, "aggregator", "Blockchain lifecycle desynchronized; writes disabled")

        if not self.enabled or not self.bridge:
            return self._fallback_result("start_voting", round_id, "aggregator", "Shadow adapter disabled or offline")

        # Phase H: If round is NOT_STARTED on-chain (openRound failed), abort immediately without waiting
        try:
            curr_phase = self.bridge.get_round_phase(round_id)
            if curr_phase == RoundPhase.NOT_STARTED.value:
                err = f"Round {round_id} is NOT_STARTED on-chain (openRound failed). Skipping voting phase start immediately."
                logger.warning(f"[ShadowAdapter] {err}")
                self._mark_desynchronized(round_id, err)
                return self._fallback_result("start_voting", round_id, "aggregator", err)
            if curr_phase >= RoundPhase.VOTING.value:
                logger.info(
                    f"[ShadowAdapter] Round {round_id} is already in phase {RoundPhase(curr_phase).name}. startVotingPhase idempotent."
                )
                return {
                    "blockchain_ok": True,
                    "event": "start_voting",
                    "round": round_id,
                    "transaction_hash": "0x" + "00" * 32,
                    "block_number": 0,
                    "gas_used": 0,
                    "latency_ms": 0.0,
                    "idempotent": True,
                }
        except Exception as phase_err:
            logger.debug(f"[ShadowAdapter] Error checking roundPhase in on_voting_started: {phase_err}")

        effective_timeout = timeout_s if timeout_s is not None else getattr(self, "hash_ready_timeout_s", 180.0)
        default_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        if expected_agents is not None:
            agents_to_check = expected_agents
        else:
            try:
                agents_to_check = [
                    a for a in default_agents
                    if self.bridge.was_active_in_round(round_id, a)
                ]
                if not agents_to_check:
                    agents_to_check = [a for a in default_agents if not (round_id >= 10 and a == "jetson")]
            except Exception:
                agents_to_check = [a for a in default_agents if not (round_id >= 10 and a == "jetson")]

        # 1. READ ONLY poll until all expected agents have submitted model hashes on-chain
        t_start = time.perf_counter()
        all_confirmed = False
        missing_agents = list(agents_to_check)

        logger.info(
            f"[ShadowAdapter] Verifying on-chain model hashes for {len(agents_to_check)} agents in r{round_id} "
            f"before startVotingPhase (timeout: {effective_timeout}s)..."
        )

        while (time.perf_counter() - t_start) < effective_timeout:
            try:
                missing_agents = [
                    a for a in agents_to_check
                    if not self.bridge.has_submitted_hash(round_id, a)
                ]
                if not missing_agents:
                    all_confirmed = True
                    break
            except Exception as read_err:
                logger.debug(f"[ShadowAdapter] Polling hasSubmittedHash error: {read_err}")
            time.sleep(poll_interval_s)

        if not all_confirmed:
            error_msg = (
                f"Timeout ({effective_timeout}s) waiting for on-chain model hashes in round {round_id}. "
                f"Missing agents on-chain: {missing_agents}. startVotingPhase aborted."
            )
            logger.warning(f"[ShadowAdapter] {error_msg}")
            self._mark_desynchronized(round_id, error_msg)
            self._log_event(
                round_id=round_id,
                event_type="start_voting",
                agent="aggregator",
                blockchain_ok=False,
                latency_ms=(time.perf_counter() - t_start) * 1000.0,
                error=error_msg,
                details={"missing_agents": missing_agents, "expected_agents": agents_to_check},
            )
            return {
                "blockchain_ok": False,
                "event": "start_voting",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
                "missing_agents": missing_agents,
            }

        # 2. All confirmed! Verify phase is HASH_SUBMISSION before calling startVotingPhase (Phase D)
        try:
            curr_p = self.bridge.get_round_phase(round_id)
            if isinstance(curr_p, int) and curr_p != RoundPhase.HASH_SUBMISSION.value:
                if curr_p >= RoundPhase.VOTING.value:
                    logger.info(f"[ShadowAdapter] Round {round_id} already in phase {RoundPhase(curr_p).name}. startVotingPhase idempotent.")
                    return {"blockchain_ok": True, "event": "start_voting", "round": round_id, "idempotent": True}
                error_msg = f"Cannot start voting: round {round_id} phase is {curr_p}, expected HASH_SUBMISSION (1)"
                logger.warning(f"[ShadowAdapter] {error_msg}")
                self._mark_desynchronized(round_id, error_msg)
                return self._fallback_result("start_voting", round_id, "aggregator", error_msg)
        except Exception as p_err:
            logger.debug(f"[ShadowAdapter] Error checking round phase before startVotingPhase: {p_err}")

        t0 = time.perf_counter()
        try:
            res = self.bridge.start_voting(round_id)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self._voting_started[round_id] = True
            self._set_round_blockchain_status(round_id, "VOTING")

            self._log_event(
                round_id=round_id,
                event_type="start_voting",
                agent="aggregator",
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"confirmed_on_chain": True},
            )
            return {
                "blockchain_ok": True,
                "event": "start_voting",
                "round": round_id,
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
                "confirmed_on_chain": True,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            logger.warning(f"[ShadowAdapter] on_voting_started failed for round {round_id}: {error_msg}")
            self._mark_desynchronized(round_id, f"startVotingPhase failed: {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="start_voting",
                agent="aggregator",
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
            )
            return {
                "blockchain_ok": False,
                "event": "start_voting",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_vote_decided(
        self,
        voter_name: str,
        candidate_name: str,
        round_id: int,
        decision: Any,
        timeout_s: Optional[float] = None,
        poll_interval_s: float = 0.5,
    ) -> Dict[str, Any]:
        """
        Hook: An agent has cross-evaluated a candidate peer and generated a vote decision.
        Action: Map decision to Solidity enum, submit on-chain (submitVote).
        
        PHASE GUARD & DUPLICATE PROTECTION:
        Polls until contract roundPhase == VOTING (bounded timeout).
        Submits vote ONLY if phase is confirmed VOTING on-chain.
        Marks _votes_submitted state ONLY after successful receipt (status == 1).
        Does not submit duplicate voter->candidate votes.
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_vote_decided for {voter_name}->{candidate_name} r{round_id}: blockchain desynchronized")
            return self._fallback_result("submit_vote", round_id, voter_name, "Blockchain lifecycle desynchronized; writes disabled")

        # Step A: Map off-chain decision to Solidity enum
        vote_enum = map_fl_decision_to_vote(decision)

        # State Machine Guards (Phase E & H)
        if voter_name.lower() == candidate_name.lower():
            err = f"Self-vote prevented: voter '{voter_name}' cannot vote for itself"
            logger.debug(f"[ShadowAdapter] {err}")
            return self._fallback_result("submit_vote", round_id, voter_name, err)

        if not self.enabled or not self.bridge:
            return self._fallback_result(
                "submit_vote",
                round_id,
                voter_name,
                "Shadow adapter disabled or offline",
                details={"candidate": candidate_name, "decision": vote_enum.name},
            )

        # Check cluster-wide failure status
        if self._get_round_blockchain_status(round_id) == "FAILED":
            err = f"Round {round_id} blockchain status is FAILED. Skipping vote submission."
            logger.warning(f"[ShadowAdapter] {err}")
            return self._fallback_result(
                "submit_vote",
                round_id,
                voter_name,
                err,
                details={"candidate": candidate_name, "decision": vote_enum.name},
            )

        # Step B: Prevent duplicate vote submission
        vote_key = (round_id, voter_name, candidate_name)
        if self._votes_submitted.get(vote_key, False):
            logger.debug(f"[ShadowAdapter] Vote already submitted for {voter_name}->{candidate_name} r{round_id}")
            return {
                "blockchain_ok": True,
                "event": "submit_vote",
                "round": round_id,
                "voter": voter_name,
                "candidate": candidate_name,
                "decision": vote_enum.name,
                "duplicate": True,
            }

        # Verify voter and candidate active in round
        try:
            if not self.bridge.was_active_in_round(round_id, voter_name):
                err = f"Inactive voter: '{voter_name}' was not active in round {round_id}"
                logger.warning(f"[ShadowAdapter] {err}")
                return self._fallback_result("submit_vote", round_id, voter_name, err)
            if not self.bridge.was_active_in_round(round_id, candidate_name):
                err = f"Inactive candidate: '{candidate_name}' was not active in round {round_id}"
                logger.warning(f"[ShadowAdapter] {err}")
                return self._fallback_result("submit_vote", round_id, voter_name, err)
        except Exception as active_err:
            logger.debug(f"[ShadowAdapter] Error checking active status: {active_err}")

        effective_timeout = timeout_s if timeout_s is not None else getattr(self, "vote_phase_timeout_s", 180.0)

        # Step C: Phase Guard - Poll until phase == VOTING (value 2)
        t_start = time.perf_counter()
        in_voting_phase = False
        while (time.perf_counter() - t_start) < effective_timeout:
            try:
                phase_val = self.bridge.get_round_phase(round_id)
                if phase_val == RoundPhase.VOTING.value:
                    in_voting_phase = True
                    break
            except Exception as e:
                logger.debug(f"[ShadowAdapter] Error reading roundPhase in on_vote_decided: {e}")
            time.sleep(poll_interval_s)

        if not in_voting_phase:
            error_msg = (
                f"Timeout ({effective_timeout}s) waiting for VOTING phase for round {round_id}. "
                f"Current contract phase is not VOTING. submitVote aborted for {voter_name}->{candidate_name}."
            )
            logger.warning(f"[ShadowAdapter] {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="submit_vote",
                agent=voter_name,
                blockchain_ok=False,
                latency_ms=(time.perf_counter() - t_start) * 1000.0,
                error=error_msg,
                details={"candidate": candidate_name, "decision": vote_enum.name},
            )
            return {
                "blockchain_ok": False,
                "event": "submit_vote",
                "round": round_id,
                "voter": voter_name,
                "candidate": candidate_name,
                "decision": vote_enum.name,
                "error": error_msg,
            }

        # Step D: Submit vote
        t0 = time.perf_counter()
        try:
            res = self.bridge.submit_vote(voter_name, round_id, candidate_name, vote_enum)
            latency_ms = (time.perf_counter() - t0) * 1000.0

            # Mark state ONLY after receipt.status == 1 (verified in bridge._send_signed_transaction)
            self._votes_submitted[vote_key] = True

            self._log_event(
                round_id=round_id,
                event_type="submit_vote",
                agent=voter_name,
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"candidate": candidate_name, "decision": vote_enum.name, "decision_val": int(vote_enum)},
            )
            return {
                "blockchain_ok": True,
                "event": "submit_vote",
                "round": round_id,
                "voter": voter_name,
                "candidate": candidate_name,
                "decision": vote_enum.name,
                "decision_val": int(vote_enum),
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            logger.warning(
                f"[ShadowAdapter] on_vote_decided failed for {voter_name}->{candidate_name} r{round_id}: {error_msg}"
            )
            self._log_event(
                round_id=round_id,
                event_type="submit_vote",
                agent=voter_name,
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
                details={"candidate": candidate_name, "decision": vote_enum.name},
            )
            return {
                "blockchain_ok": False,
                "event": "submit_vote",
                "round": round_id,
                "voter": voter_name,
                "candidate": candidate_name,
                "decision": vote_enum.name,
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_voting_completed(
        self,
        round_id: int,
        timeout_s: Optional[float] = None,
        poll_interval_s: float = 1.0,
    ) -> Dict[str, Any]:
        """
        Hook: All votes have been published on Redis and collected off-chain.
        Action: Aggregator finalizes voting on-chain (finalizeVoting -> VOTING_FINALIZED).
        
        VOTE COMPLETION GUARD:
        Polls until:
          roundPhase(round_id) == VOTING
          AND roundVoteCount(round_id) == roundExpectedVoteCount(round_id)
        Only then sends finalizeVoting.
        Marks _voting_finalized[round_id] only after success (receipt.status == 1).
        Timeout is configurable via BESU_VOTE_FINALIZE_TIMEOUT_S (default: 120.0s).
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_voting_completed for round {round_id}: blockchain desynchronized")
            return self._fallback_result(
                "finalize_voting", round_id, "aggregator", "Blockchain lifecycle desynchronized; writes disabled"
            )

        if not self.enabled or not self.bridge:
            return self._fallback_result(
                "finalize_voting", round_id, "aggregator", "Shadow adapter disabled or offline"
            )

        # Phase H: Check if round is NOT_STARTED (openRound failed) - abort immediately without waiting 120s
        try:
            curr_phase = self.bridge.get_round_phase(round_id)
            if curr_phase == RoundPhase.NOT_STARTED.value:
                err = f"Round {round_id} is NOT_STARTED on-chain (openRound failed). Skipping finalizeVoting wait immediately."
                logger.warning(f"[ShadowAdapter] {err}")
                self._mark_desynchronized(round_id, err)
                return self._fallback_result("finalize_voting", round_id, "aggregator", err)
            if curr_phase >= RoundPhase.VOTING_FINALIZED.value:
                logger.info(
                    f"[ShadowAdapter] Round {round_id} is already in phase {RoundPhase(curr_phase).name}. finalizeVoting idempotent."
                )
                return {
                    "blockchain_ok": True,
                    "event": "finalize_voting",
                    "round": round_id,
                    "transaction_hash": "0x" + "00" * 32,
                    "block_number": 0,
                    "gas_used": 0,
                    "latency_ms": 0.0,
                    "idempotent": True,
                }
        except Exception as phase_err:
            logger.debug(f"[ShadowAdapter] Error checking roundPhase in on_voting_completed: {phase_err}")

        effective_timeout = timeout_s if timeout_s is not None else getattr(self, "vote_finalize_timeout_s", 120.0)

        # 1. READ roundExpectedVoteCount and poll until roundVoteCount == expected
        t_start = time.perf_counter()
        votes_complete = False
        expected_votes = 0
        actual_votes = 0

        try:
            expected_votes = self.bridge.get_round_expected_vote_count(round_id)
        except Exception as e:
            logger.warning(f"[ShadowAdapter] Error fetching expected vote count for r{round_id}: {e}")

        logger.info(
            f"[ShadowAdapter] Verifying on-chain votes for r{round_id} before finalizeVoting "
            f"(expected: {expected_votes}, timeout: {effective_timeout}s)..."
        )

        while (time.perf_counter() - t_start) < effective_timeout:
            try:
                phase_val = self.bridge.get_round_phase(round_id)
                actual_votes = self.bridge.get_round_vote_count(round_id)
                if expected_votes == 0:
                    expected_votes = self.bridge.get_round_expected_vote_count(round_id)

                if phase_val == RoundPhase.VOTING.value and actual_votes >= expected_votes and expected_votes > 0:
                    votes_complete = True
                    break
            except Exception as e:
                logger.debug(f"[ShadowAdapter] Polling on-chain vote count error: {e}")
            time.sleep(poll_interval_s)

        is_quorum_finalization = False

        if not votes_complete:
            logger.info(
                f"[BLOCKCHAIN-SHADOW] voting timeout reached with {actual_votes}/{expected_votes} votes (r{round_id})"
            )
            diag = {}
            try:
                diag = self.bridge.can_finalize_voting(round_id)
            except Exception as diag_err:
                logger.debug(f"[ShadowAdapter] Error checking can_finalize_voting: {diag_err}")

            if diag.get("can_finalize", False):
                logger.info(
                    f"[BLOCKCHAIN-SHADOW] quorum accepted for partial finalization (r{round_id})"
                )
                is_quorum_finalization = True
            else:
                logger.warning(
                    f"[BLOCKCHAIN-SHADOW] quorum insufficient; blockchain fail-open (r{round_id})"
                )
                error_msg = (
                    f"Timeout ({effective_timeout}s) waiting for complete on-chain votes in round {round_id}. "
                    f"Recorded: {actual_votes}/{expected_votes}, quorum insufficient. finalizeVoting aborted."
                )
                self._mark_desynchronized(round_id, error_msg)
                self._log_event(
                    round_id=round_id,
                    event_type="finalize_voting",
                    agent="aggregator",
                    blockchain_ok=False,
                    latency_ms=(time.perf_counter() - t_start) * 1000.0,
                    error=error_msg,
                    details={"actual_votes": actual_votes, "expected_votes": expected_votes, "diag": diag},
                )
                return {
                    "blockchain_ok": False,
                    "event": "finalize_voting",
                    "round": round_id,
                    "agent": "aggregator",
                    "error": error_msg,
                    "actual_votes": actual_votes,
                    "expected_votes": expected_votes,
                    "diag": diag,
                }
        else:
            logger.info(
                f"[BLOCKCHAIN-SHADOW] voting complete {actual_votes}/{expected_votes} (r{round_id})"
            )

        t0 = time.perf_counter()
        try:
            res = self.bridge.finalize_voting(round_id)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self._voting_finalized[round_id] = True
            self._set_round_blockchain_status(round_id, "VOTING_FINALIZED")

            if is_quorum_finalization:
                logger.info(
                    f"[BLOCKCHAIN-SHADOW] voting finalized on-chain using quorum (r{round_id})"
                )
            else:
                logger.info(
                    f"[BLOCKCHAIN-SHADOW] voting finalized on-chain (r{round_id})"
                )

            self._log_event(
                round_id=round_id,
                event_type="finalize_voting",
                agent="aggregator",
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"confirmed_on_chain": True, "quorum_used": is_quorum_finalization},
            )
            return {
                "blockchain_ok": True,
                "event": "finalize_voting",
                "round": round_id,
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
                "confirmed_on_chain": True,
                "quorum_used": is_quorum_finalization,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            logger.warning(f"[ShadowAdapter] on_voting_completed failed for round {round_id}: {error_msg}")
            self._mark_desynchronized(round_id, f"finalizeVoting failed: {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="finalize_voting",
                agent="aggregator",
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
            )
            return {
                "blockchain_ok": False,
                "event": "finalize_voting",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_global_model_ready(
        self,
        round_id: int,
        global_model_or_path: Any,
    ) -> Dict[str, Any]:
        """
        Hook: Aggregator has performed robust aggregation (TrimmedMean / weighted) and built global model.
        Action: Deterministically compute SHA-256 hash off-chain, cache it in memory for this round.
        NOTE: Does NOT call registerGlobalModelHash yet, because FLTrustRegistry requires
        both global model hash AND Merkle root, which becomes available later in the lifecycle.
        Authoritative Source: aggregator.py `weighted_aggregate` / `publish_global_model`.
        """
        # Step A: Compute deterministic SHA-256 hash OFF-CHAIN
        try:
            global_hash = compute_model_hash(global_model_or_path)
        except Exception as hash_err:
            error_msg = f"Off-chain global model hashing failed: {hash_err}"
            logger.error(f"[ShadowAdapter] {error_msg}")
            return {
                "blockchain_ok": False,
                "event": "cache_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
            }

        # Cache in memory for this round
        self._cached_global_hashes[round_id] = global_hash
        self._global_hash_registered[round_id] = False

        self._log_event(
            round_id=round_id,
            event_type="cache_global_model_hash",
            agent="aggregator",
            blockchain_ok=True,
            latency_ms=0.0,
            details={"global_hash": global_hash, "status": "cached_awaiting_merkle_root"},
        )
        return {
            "blockchain_ok": True,
            "event": "cache_global_model_hash",
            "round": round_id,
            "agent": "aggregator",
            "global_hash": global_hash,
            "cached": True,
        }

    def on_merkle_root_ready(
        self,
        round_id: int,
        merkle_root: Any,
    ) -> Dict[str, Any]:
        """
        Hook: Audit Merkle root for the round is finalized.
        Action: Validate/normalize Merkle root as bytes32, retrieve cached global model hash
        for this round, and submit the combined registration transaction to Besu (registerGlobalModelHash).
        Authoritative Source: MerkleTree audit / Block creation.
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_merkle_root_ready for round {round_id}: blockchain desynchronized")
            return self._fallback_result(
                "register_global_model_hash",
                round_id,
                "aggregator",
                "Blockchain lifecycle desynchronized; writes disabled",
            )

        # 1. Validate / normalize Merkle root as bytes32
        try:
            if isinstance(merkle_root, (bytes, bytearray)):
                norm_merkle = normalize_bytes32(merkle_root)
            elif isinstance(merkle_root, str):
                clean_str = merkle_root.strip()
                if len(clean_str) in (64, 66):
                    norm_merkle = normalize_bytes32(clean_str)
                else:
                    norm_merkle = normalize_bytes32(hashlib.sha256(clean_str.encode("utf-8")).hexdigest())
            else:
                norm_merkle = normalize_bytes32(hashlib.sha256(str(merkle_root).encode("utf-8")).hexdigest())
        except Exception as val_err:
            error_msg = f"Failed to normalize Merkle root: {val_err}"
            logger.error(f"[ShadowAdapter] {error_msg}")
            return {
                "blockchain_ok": False,
                "event": "register_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
            }

        # 2. Retrieve cached global model hash
        cached_global_hash = self._cached_global_hashes.get(round_id)
        if not cached_global_hash:
            error_msg = f"No cached global model hash found for round {round_id}. Call on_global_model_ready first."
            logger.error(f"[ShadowAdapter] {error_msg}")
            return {
                "blockchain_ok": False,
                "event": "register_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
            }

        if not self.enabled or not self.bridge:
            return self._fallback_result(
                "register_global_model_hash",
                round_id,
                "aggregator",
                "Shadow adapter disabled or offline",
                details={"global_hash": cached_global_hash, "merkle_root": norm_merkle.hex()},
            )

        # Phase H: Check if round is NOT_STARTED (openRound failed)
        try:
            phase_val = self.bridge.get_round_phase(round_id)
            if phase_val == RoundPhase.NOT_STARTED.value:
                err = f"Round {round_id} is NOT_STARTED on-chain (openRound failed). Skipping registration immediately."
                logger.warning(f"[ShadowAdapter] {err}")
                self._mark_desynchronized(round_id, err)
                return self._fallback_result(
                    "register_global_model_hash",
                    round_id,
                    "aggregator",
                    err,
                    details={"global_hash": cached_global_hash, "merkle_root": norm_merkle.hex()},
                )
            if phase_val != RoundPhase.VOTING_FINALIZED.value and phase_val < RoundPhase.GLOBAL_MODEL_REGISTERED.value:
                error_msg = (
                    f"Cannot register global model hash for round {round_id}: "
                    f"voting phase is not finalized on-chain (contract phase: {phase_val}, "
                    f"expected {RoundPhase.VOTING_FINALIZED.value})."
                )
                logger.warning(f"[ShadowAdapter] {error_msg}")
                return {
                    "blockchain_ok": False,
                    "event": "register_global_model_hash",
                    "round": round_id,
                    "agent": "aggregator",
                    "error": error_msg,
                }
        except Exception as phase_err:
            error_msg = f"Failed to verify contract phase before registering global model hash: {phase_err}"
            logger.warning(f"[ShadowAdapter] {error_msg}")
            return {
                "blockchain_ok": False,
                "event": "register_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "error": error_msg,
            }

        # 3. Submit on-chain registration transaction
        t0 = time.perf_counter()
        try:
            res = self.bridge.register_global_model_hash(round_id, cached_global_hash, norm_merkle)
            latency_ms = (time.perf_counter() - t0) * 1000.0

            self._global_hash_registered[round_id] = True
            self._set_round_blockchain_status(round_id, "GLOBAL_REGISTERED")

            self._log_event(
                round_id=round_id,
                event_type="register_global_model_hash",
                agent="aggregator",
                blockchain_ok=True,
                latency_ms=latency_ms,
                tx_hash=res.get("transaction_hash"),
                block_number=res.get("block_number"),
                gas_used=res.get("gas_used", 0),
                details={"global_hash": cached_global_hash, "merkle_root": norm_merkle.hex(), "confirmed_on_chain": True},
            )
            return {
                "blockchain_ok": True,
                "event": "register_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "global_hash": cached_global_hash,
                "merkle_root": norm_merkle.hex(),
                "transaction_hash": res.get("transaction_hash"),
                "block_number": res.get("block_number"),
                "gas_used": res.get("gas_used", 0),
                "latency_ms": latency_ms,
                "confirmed_on_chain": True,
            }
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            error_msg = str(exc)
            self._global_hash_registered[round_id] = False
            logger.warning(f"[ShadowAdapter] on_merkle_root_ready failed for round {round_id}: {error_msg}")
            self._mark_desynchronized(round_id, f"registerGlobalModelHash failed: {error_msg}")
            self._log_event(
                round_id=round_id,
                event_type="register_global_model_hash",
                agent="aggregator",
                blockchain_ok=False,
                latency_ms=latency_ms,
                error=error_msg,
                details={"global_hash": cached_global_hash, "merkle_root": norm_merkle.hex()},
            )
            return {
                "blockchain_ok": False,
                "event": "register_global_model_hash",
                "round": round_id,
                "agent": "aggregator",
                "global_hash": cached_global_hash,
                "merkle_root": norm_merkle.hex(),
                "error": error_msg,
                "latency_ms": latency_ms,
            }

    def on_round_completed(self, round_id: int) -> Dict[str, Any]:
        """
        Hook: Round lifecycle completed.
        Action: Only call finalize_round(round_id) after the global model hash + Merkle root
        registration succeeded. If registration failed or was skipped, log the failure, do not
        crash FL/MAS, do not alter the FL round result, and clean up the round cache.
        Authoritative Source: agent.py `consensus_and_blockchain_fn` / aggregator.py loop end.
        """
        if self.is_desynchronized:
            logger.debug(f"[ShadowAdapter] Skipping on_round_completed for round {round_id}: blockchain desynchronized")
            return self._fallback_result(
                "finalize_round", round_id, "aggregator", "Blockchain lifecycle desynchronized; writes disabled"
            )

        is_reg_ok = self._global_hash_registered.get(round_id, False)

        try:
            # Guard: Check if round is NOT_STARTED (Phase H)
            phase_val = -1
            if self.bridge:
                try:
                    phase_val = self.bridge.get_round_phase(round_id)
                except Exception as e:
                    logger.debug(f"[ShadowAdapter] Error checking phase in on_round_completed: {e}")

            if phase_val == RoundPhase.NOT_STARTED.value:
                err = f"Round {round_id} is NOT_STARTED on-chain. Skipping finalizeRound immediately."
                logger.warning(f"[ShadowAdapter] {err}")
                self._mark_desynchronized(round_id, err)
                return self._fallback_result("finalize_round", round_id, "aggregator", err)

            if phase_val == RoundPhase.FINALIZED.value:
                logger.info(f"[ShadowAdapter] Round {round_id} is already in phase FINALIZED. finalizeRound idempotent.")
                return {
                    "blockchain_ok": True,
                    "event": "finalize_round",
                    "round": round_id,
                    "agent": "aggregator",
                    "transaction_hash": "0x" + "00" * 32,
                    "block_number": 0,
                    "gas_used": 0,
                    "latency_ms": 0.0,
                    "idempotent": True,
                }

            if not is_reg_ok or phase_val != RoundPhase.GLOBAL_MODEL_REGISTERED.value:
                error_msg = (
                    f"Skipping on-chain finalizeRound for round {round_id}: "
                    f"preceding registration incomplete or phase not GLOBAL_MODEL_REGISTERED "
                    f"(registered={is_reg_ok}, phase={phase_val})."
                )
                logger.warning(f"[ShadowAdapter] {error_msg}")
                self._log_event(
                    round_id=round_id,
                    event_type="finalize_round",
                    agent="aggregator",
                    blockchain_ok=False,
                    latency_ms=0.0,
                    error=error_msg,
                    details={"skipped": True},
                )
                return {
                    "blockchain_ok": False,
                    "event": "finalize_round",
                    "round": round_id,
                    "agent": "aggregator",
                    "error": error_msg,
                    "skipped": True,
                    "latency_ms": 0.0,
                }

            if not self.enabled or not self.bridge:
                return self._fallback_result(
                    "finalize_round", round_id, "aggregator", "Shadow adapter disabled or offline"
                )

            t0 = time.perf_counter()
            try:
                res = self.bridge.finalize_round(round_id)
                latency_ms = (time.perf_counter() - t0) * 1000.0
                self._set_round_blockchain_status(round_id, "FINALIZED")

                self._log_event(
                    round_id=round_id,
                    event_type="finalize_round",
                    agent="aggregator",
                    blockchain_ok=True,
                    latency_ms=latency_ms,
                    tx_hash=res.get("transaction_hash"),
                    block_number=res.get("block_number"),
                    gas_used=res.get("gas_used", 0),
                    details={"confirmed_on_chain": True},
                )
                return {
                    "blockchain_ok": True,
                    "event": "finalize_round",
                    "round": round_id,
                    "transaction_hash": res.get("transaction_hash"),
                    "block_number": res.get("block_number"),
                    "gas_used": res.get("gas_used", 0),
                    "latency_ms": latency_ms,
                    "confirmed_on_chain": True,
                }
            except Exception as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                error_msg = str(exc)
                logger.warning(f"[ShadowAdapter] on_round_completed failed for round {round_id}: {error_msg}")
                self._mark_desynchronized(round_id, f"finalizeRound failed: {error_msg}")
                self._log_event(
                    round_id=round_id,
                    event_type="finalize_round",
                    agent="aggregator",
                    blockchain_ok=False,
                    latency_ms=latency_ms,
                    error=error_msg,
                )
                return {
                    "blockchain_ok": False,
                    "event": "finalize_round",
                    "round": round_id,
                    "agent": "aggregator",
                    "error": error_msg,
                    "latency_ms": latency_ms,
                }
        finally:
            # Explicit round-local cache cleanup to prevent cross-round data leakage
            self._cached_global_hashes.pop(round_id, None)
            self._global_hash_registered.pop(round_id, None)

    # -------------------------------------------------------------------------
    # READ-ONLY SHADOW COMPARISON & AUDITING UTILITIES
    # -------------------------------------------------------------------------

    def compare_trust_scores(
        self,
        round_id: int,
        local_trust_scores: Dict[str, float],
    ) -> Dict[str, Any]:
        """
        Non-blocking shadow comparison: compare off-chain MAS trust scores (0.0 - 1.0)
        with on-chain FLTrustRegistry trust scores (0 - 1000 scaled by 1000).
        """
        if not self.bridge or not self.is_connected:
            return {"comparison_ok": False, "reason": "bridge_unavailable"}

        comparison: Dict[str, Any] = {}
        divergences = 0
        for agent_name, local_score in local_trust_scores.items():
            try:
                on_chain_raw = self.bridge.get_trust(agent_name)
                on_chain_normalized = on_chain_raw / 1000.0
                match = abs(on_chain_normalized - local_score) < 1e-3
                if not match:
                    divergences += 1
                comparison[agent_name] = {
                    "local_trust": local_score,
                    "on_chain_raw": on_chain_raw,
                    "on_chain_normalized": on_chain_normalized,
                    "match": match,
                }
            except Exception as read_err:
                comparison[agent_name] = {"error": str(read_err)}

        return {
            "round_id": round_id,
            "comparison_ok": divergences == 0,
            "divergence_count": divergences,
            "scores": comparison,
        }

    def compare_consensus(
        self,
        round_id: int,
        local_consensus: Dict[str, str],
    ) -> Dict[str, Any]:
        """
        Non-blocking shadow comparison: compare off-chain consensus outcomes
        ("ACCEPTED" / "REJECTED") with on-chain FLTrustRegistry round decisions.
        """
        if not self.bridge or not self.is_connected:
            return {"comparison_ok": False, "reason": "bridge_unavailable"}

        comparison: Dict[str, Any] = {}
        divergences = 0
        for agent_name, local_decision in local_consensus.items():
            try:
                on_chain_dec = self.bridge.get_round_decision(round_id, agent_name)
                expected_enum = map_fl_decision_to_vote(local_decision)
                match = (on_chain_dec == expected_enum)
                if not match:
                    divergences += 1
                comparison[agent_name] = {
                    "local_decision": local_decision,
                    "on_chain_decision": on_chain_dec.name if hasattr(on_chain_dec, "name") else on_chain_dec,
                    "match": match,
                }
            except Exception as read_err:
                comparison[agent_name] = {"error": str(read_err)}

        return {
            "round_id": round_id,
            "comparison_ok": divergences == 0,
            "divergence_count": divergences,
            "consensus": comparison,
        }

    # -------------------------------------------------------------------------
    # METRICS & EXPORT HELPERS
    # -------------------------------------------------------------------------

    def get_metrics_summary(self) -> Dict[str, Any]:
        """Retrieve in-memory performance and reliability metrics summary."""
        return self.metrics.get_global_summary()

    def get_round_metrics(self, round_id: int) -> Dict[str, Any]:
        """Retrieve metrics for a specific FL round."""
        return self.metrics.get_round_summary(round_id)

    def export_metrics(self, file_path: Optional[Union[str, Path]] = None) -> Path:
        """Export full metrics to disk for PFE paper and thesis analysis."""
        target = Path(file_path) if file_path else self.metrics_file
        assert_inside_v2(target)
        self.metrics.export_json(target)
        logger.info(f"[ShadowAdapter] Exported blockchain metrics to: {target}")
        return target

    def _fallback_result(
        self,
        event: str,
        round_id: int,
        agent: Optional[str],
        reason: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Construct standard non-blocking failure dictionary."""
        self._log_event(
            round_id=round_id,
            event_type=event,
            agent=agent,
            blockchain_ok=False,
            latency_ms=0.0,
            error=reason,
            details=details,
        )
        return {
            "blockchain_ok": False,
            "event": event,
            "round": round_id,
            "agent": agent,
            "error": reason,
            "latency_ms": 0.0,
            "details": details or {},
        }
