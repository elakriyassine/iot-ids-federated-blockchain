"""
Hyperledger Besu QBFT Blockchain Bridge for FL-Chain-MAS (Shadow Mode).

This module provides the integration layer between the Federated Learning
Multi-Agent System and the on-chain FLTrustRegistry smart contract running
on a private Hyperledger Besu QBFT network.

SHADOW MODE PRINCIPLE:
This bridge does NOT evaluate whether model updates are mathematically valid.
It acts strictly as an identity, signed audit trail, trust recording, and
consensus verification layer for the FL protocol.
"""
import json
import logging
import os
import threading
import time
from enum import IntEnum
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union, Any

from eth_account import Account
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

logger = logging.getLogger("BesuFLBridge")

# Process-global lock registry keyed by checksummed sender address
_SENDER_LOCKS: Dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def get_sender_lock(address: str) -> threading.RLock:
    """
    Process-global re-entrant lock keyed by Ethereum address.
    Ensures all transactions for a single sender are strictly serialized
    across multiple BesuFLBridge instances or concurrent threads.
    """
    addr = Web3.to_checksum_address(address)
    with _LOCKS_GUARD:
        if addr not in _SENDER_LOCKS:
            _SENDER_LOCKS[addr] = threading.RLock()
        return _SENDER_LOCKS[addr]


def _is_nonce_or_known_error(exc: Exception) -> bool:
    """Detect whether an exception is an RPC nonce collision or known transaction error."""
    msg = str(exc).lower()
    patterns = [
        "nonce too low",
        "replacement transaction underpriced",
        "already known",
        "known transaction",
        "transaction with the same hash was already imported",
    ]
    if any(p in msg for p in patterns):
        return True
    for arg in getattr(exc, "args", []):
        if isinstance(arg, dict):
            m = str(arg.get("message", "")).lower()
            if any(p in m for p in patterns):
                return True
    return False


BASE_DIR = Path(__file__).resolve().parent
BESU_RPC_URL = os.getenv(
    "BESU_RPC_URL",
    "http://127.0.0.1:18545"
)
DEFAULT_RPC_URL = BESU_RPC_URL
DEFAULT_CHAIN_ID = 1337


class VoteDecision(IntEnum):
    """Voting decisions matching FLTrustRegistry.VoteDecision."""
    NONE = 0
    ACCEPT = 1
    REJECT = 2
    ABSTAIN = 3


class RoundPhase(IntEnum):
    """Round lifecycle phases matching FLTrustRegistry.RoundPhase."""
    NOT_STARTED = 0
    HASH_SUBMISSION = 1
    VOTING = 2
    VOTING_FINALIZED = 3
    GLOBAL_MODEL_REGISTERED = 4
    FINALIZED = 5


def normalize_bytes32(val: Union[str, bytes, bytearray]) -> bytes:
    """
    Safely normalize model hashes into bytes32.
    Accepts:
      - 64-char hex string (with or without '0x' prefix)
      - exactly 32 raw bytes
    Rejects invalid lengths or formats.
    """
    if isinstance(val, (bytes, bytearray)):
        if len(val) != 32:
            raise ValueError(f"Invalid byte length for bytes32: {len(val)} (expected 32)")
        return bytes(val)
    elif isinstance(val, str):
        s = val.strip()
        if s.startswith("0x") or s.startswith("0X"):
            s = s[2:]
        if len(s) != 64:
            raise ValueError(f"Invalid hex string length: {len(s)} chars (expected 64 chars / 32 bytes)")
        try:
            return bytes.fromhex(s)
        except ValueError as err:
            raise ValueError(f"Invalid hex characters in model hash: {err}") from err
    else:
        raise TypeError(f"Unsupported type for bytes32 conversion: {type(val).__name__}")


class BesuFLBridge:
    """
    Bridge client for FL-Chain-MAS interacting with FLTrustRegistry on Besu QBFT.
    Manages explicit transaction signing with gasPrice=0 legacy pricing.
    """

    def __init__(
        self,
        rpc_url: Optional[str] = None,
        contract_address: Optional[str] = None,
        contract_abi: Optional[List[Dict[str, Any]]] = None,
        abi: Optional[List[Dict[str, Any]]] = None,
        config_path: Optional[Union[str, Path]] = None,
        secrets_path: Optional[Union[str, Path]] = None,
        contract_deployed_path: Optional[Union[str, Path]] = None,
    ):
        self.rpc_url = rpc_url or BESU_RPC_URL
        self.chain_id = DEFAULT_CHAIN_ID

        # 1. Connect to Besu JSON-RPC with POA middleware
        self.w3 = Web3(Web3.HTTPProvider(self.rpc_url))
        self.w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)

        # 2. Load configurations and artifacts
        self.base_dir = BASE_DIR
        self._config_path = Path(config_path) if config_path else self.base_dir / "network_config.json"
        self._secrets_path = Path(secrets_path) if secrets_path else self.base_dir / "secrets" / "test_accounts.json"
        self._deployed_path = Path(contract_deployed_path) if contract_deployed_path else self.base_dir / "contract_deployed.json"

        self.public_config: Dict[str, Any] = {}
        self._secrets: Dict[str, Any] = {}
        self._load_configs()

        # 3. Resolve contract address and ABI (supports contract_abi or abi parameter)
        target_abi = contract_abi if contract_abi is not None else abi
        self.contract_address, self.contract_abi = self._resolve_contract(contract_address, target_abi)
        self.contract = self.w3.eth.contract(address=self.contract_address, abi=self.contract_abi)

    def _load_configs(self) -> None:
        """Load public network configuration and private test credentials."""
        if self._config_path.exists():
            with open(self._config_path, "r", encoding="utf-8") as f:
                self.public_config = json.load(f)
                self.chain_id = self.public_config.get("chain_id", DEFAULT_CHAIN_ID)

        if self._secrets_path.exists():
            with open(self._secrets_path, "r", encoding="utf-8") as f:
                self._secrets = json.load(f)

        # Map agent names to addresses and private keys
        self.agent_addresses: Dict[str, str] = {}
        for agent in self.public_config.get("fl_agents", []):
            self.agent_addresses[agent["name"]] = Web3.to_checksum_address(agent["address"])

        self.agent_keys: Dict[str, str] = {}
        for agent in self._secrets.get("fl_agents", []):
            self.agent_keys[agent["name"]] = agent["private_key"]

        # Aggregator & Deployer accounts
        agg_cfg = self.public_config.get("aggregator", {})
        self.aggregator_address = Web3.to_checksum_address(agg_cfg["address"]) if "address" in agg_cfg else None
        self.aggregator_key = self._secrets.get("aggregator", {}).get("private_key")

        dep_cfg = self.public_config.get("deployer", {})
        self.deployer_address = Web3.to_checksum_address(dep_cfg["address"]) if "address" in dep_cfg else None
        self.deployer_key = self._secrets.get("deployer", {}).get("private_key")

    def _resolve_contract(
        self,
        override_address: Optional[str],
        override_abi: Optional[List[Dict[str, Any]]]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Resolve contract address and ABI with strict safety guards."""
        # 1. Constructor override
        resolved_address = override_address
        resolved_abi = override_abi

        # 2. Environment variable override
        if not resolved_address:
            env_contract = os.getenv("BESU_CONTRACT_ADDRESS")
            if env_contract:
                resolved_address = env_contract

        # 3. Authoritative contract_deployed.json file
        if not resolved_address or not resolved_abi:
            if self._deployed_path.exists():
                with open(self._deployed_path, "r", encoding="utf-8") as f:
                    deployed_data = json.load(f)
                    if not resolved_address:
                        resolved_address = deployed_data.get("contract_address")
                    if not resolved_abi:
                        resolved_abi = deployed_data.get("abi")

        if not resolved_address:
            raise ValueError(
                f"FLTrustRegistry contract address not found at {self._deployed_path}. "
                "Provide contract_address, set BESU_CONTRACT_ADDRESS, or run deploy_contract.py."
            )
        if not resolved_abi:
            raise ValueError(
                f"FLTrustRegistry ABI not found at {self._deployed_path}. "
                "Provide abi or compile/deploy contract first."
            )

        checksummed_address = Web3.to_checksum_address(resolved_address)

        # 4. Safety Guard: Verify expected contract address if configured
        expected_address = os.getenv("BESU_EXPECTED_CONTRACT_ADDRESS")
        if expected_address:
            expected_checksummed = Web3.to_checksum_address(expected_address)
            if checksummed_address != expected_checksummed:
                raise ValueError(
                    f"Contract address safety guard FAILED: resolved address {checksummed_address} "
                    f"does not match BESU_EXPECTED_CONTRACT_ADDRESS {expected_checksummed}."
                )

        # 5. Safety Guard: Verify chain ID and bytecode existence on-chain
        if self.w3 and self.w3.is_connected():
            node_chain_id = self.w3.eth.chain_id
            if node_chain_id != self.chain_id:
                raise ValueError(
                    f"Chain ID mismatch: connected node chain ID {node_chain_id} "
                    f"does not match expected chain ID {self.chain_id}."
                )
            code = self.w3.eth.get_code(checksummed_address)
            if not code or len(code) <= 2:
                raise ValueError(
                    f"No contract bytecode deployed at {checksummed_address} on chain {node_chain_id}."
                )

        logger.info(f"[BesuFLBridge] Resolved contract: {checksummed_address} (source: {self._deployed_path})")
        return checksummed_address, resolved_abi

    def _resolve_address(self, agent: str) -> str:
        """Resolve agent name or address string to checksummed address."""
        if agent in self.agent_addresses:
            return self.agent_addresses[agent]
        return Web3.to_checksum_address(agent)

    def _get_expected_address(self, sender: str) -> Optional[str]:
        """Resolve expected checksummed Ethereum address for a given agent or role."""
        if sender == "aggregator":
            return self.aggregator_address
        if sender == "deployer":
            return self.deployer_address
        if sender in self.agent_addresses:
            return self.agent_addresses[sender]
        if isinstance(sender, str) and sender.startswith("0x") and len(sender) == 42:
            try:
                return Web3.to_checksum_address(sender)
            except ValueError:
                return None
        return None

    def _resolve_private_key(self, sender: str) -> str:
        """
        Resolve and verify private key for sender identity with strict precedence:
          1. BESU_PRIVATE_KEY_FILE (file path containing exactly one private key)
          2. BESU_PRIVATE_KEY (environment variable containing private key)
          3. secrets/test_accounts.json (fallback for host-side unit and smoke test suites)

        IDENTITY SAFETY:
        Derives the Ethereum address from the resolved private key and asserts that
        it matches the expected address for `sender`. Prevents identity forgery across
        containers or Byzantine agents.
        """
        candidate_key: Optional[str] = None
        key_source: str = ""

        # Priority 1: BESU_PRIVATE_KEY_FILE
        key_file_path = os.getenv("BESU_PRIVATE_KEY_FILE")
        if key_file_path:
            p = Path(key_file_path.strip())
            if p.is_file():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        candidate_key = f.read().strip()
                        key_source = f"file ({p})"
                except Exception as read_err:
                    raise IOError(f"Failed to read BESU_PRIVATE_KEY_FILE at {p}: {read_err}")
            else:
                raise FileNotFoundError(f"BESU_PRIVATE_KEY_FILE does not exist: {p}")

        # Priority 2: BESU_PRIVATE_KEY environment variable
        if not candidate_key:
            env_key = os.getenv("BESU_PRIVATE_KEY")
            if env_key:
                candidate_key = env_key.strip()
                key_source = "environment (BESU_PRIVATE_KEY)"

        # Priority 3: secrets/test_accounts.json fallback for host tests
        if not candidate_key:
            if sender == "aggregator":
                candidate_key = self.aggregator_key
                key_source = "secrets (aggregator)"
            elif sender == "deployer":
                candidate_key = self.deployer_key
                key_source = "secrets (deployer)"
            elif sender in self.agent_keys:
                candidate_key = self.agent_keys[sender]
                key_source = f"secrets ({sender})"

        if not candidate_key:
            raise ValueError(
                f"No private key found for sender '{sender}'. "
                "Checked BESU_PRIVATE_KEY_FILE, BESU_PRIVATE_KEY, and secrets fallback."
            )

        # Ensure hex format is clean (normalize 0x prefix)
        clean_key = candidate_key.strip()
        if not clean_key.startswith("0x") and not clean_key.startswith("0X"):
            clean_key = "0x" + clean_key

        # IDENTITY SAFETY: Derive address from key and verify match with expected sender
        try:
            derived_addr = Account.from_key(clean_key).address
        except Exception as key_err:
            raise ValueError(f"Invalid private key format from {key_source}: {key_err}")

        expected_addr = self._get_expected_address(sender)
        if expected_addr:
            if derived_addr.lower() != expected_addr.lower():
                raise PermissionError(
                    f"Identity safety violation: derived Ethereum address {derived_addr} "
                    f"from {key_source} does not match expected address {expected_addr} for sender '{sender}'. "
                    "Transaction signing aborted."
                )

        return clean_key

    def _send_signed_transaction(
        self,
        fn_call: Any,
        private_key: str,
        gas: int = 300000,
        max_retries: int = 3,
    ) -> Dict[str, Any]:
        """
        Build, sign, and broadcast an Ethereum transaction with gasPrice=0.
        Protected by process-global same-sender transaction serialization lock.
        Fetches pending nonce: eth_getTransactionCount(sender_addr, 'pending').
        Safely handles RPC nonce rejections with bounded idempotent retries.
        Waits for receipt and verifies receipt.status == 1.
        """
        sender_addr = Account.from_key(private_key).address
        sender_lock = get_sender_lock(sender_addr)

        with sender_lock:
            last_err: Optional[Exception] = None
            for attempt in range(max_retries):
                try:
                    # Allocate nonce using "pending" to observe unmined txpool transactions
                    nonce = self.w3.eth.get_transaction_count(sender_addr, "pending")

                    tx_params = {
                        "from": sender_addr,
                        "nonce": nonce,
                        "gas": gas,
                        "gasPrice": 0,
                        "chainId": self.chain_id,
                    }

                    # Build transaction with gasPrice explicitly present
                    built_tx = fn_call.build_transaction(tx_params)

                    # Sign transaction
                    signed_tx = Account.sign_transaction(built_tx, private_key)
                    local_tx_hash = signed_tx.hash
                    hex_tx_hash = local_tx_hash.hex() if hasattr(local_tx_hash, "hex") else str(local_tx_hash)
                    if not hex_tx_hash.startswith("0x"):
                        hex_tx_hash = "0x" + hex_tx_hash

                    # Broadcast transaction
                    try:
                        tx_hash = self.w3.eth.send_raw_transaction(signed_tx.raw_transaction)
                    except Exception as send_err:
                        if _is_nonce_or_known_error(send_err):
                            # Safe check: Did this signed transaction already get mined or accepted?
                            try:
                                receipt = self.w3.eth.get_transaction_receipt(local_tx_hash)
                                if receipt is not None:
                                    if receipt.status == 1:
                                        return {
                                            "transaction_hash": hex_tx_hash,
                                            "block_number": receipt.blockNumber,
                                            "gas_used": receipt.gasUsed,
                                            "status": receipt.status,
                                            "from": sender_addr,
                                        }
                                    else:
                                        raise RuntimeError(
                                            f"Transaction failed on-chain (status=0). Tx hash: {hex_tx_hash}"
                                        )
                            except RuntimeError:
                                raise
                            except Exception:
                                pass

                            # Safe check: Is it known/pending in the txpool?
                            try:
                                tx_obj = self.w3.eth.get_transaction(local_tx_hash)
                                if tx_obj is not None:
                                    receipt = self.w3.eth.wait_for_transaction_receipt(local_tx_hash)
                                    if receipt.status == 1:
                                        return {
                                            "transaction_hash": hex_tx_hash,
                                            "block_number": receipt.blockNumber,
                                            "gas_used": receipt.gasUsed,
                                            "status": receipt.status,
                                            "from": sender_addr,
                                        }
                                    else:
                                        raise RuntimeError(
                                            f"Transaction failed on-chain (status=0). Tx hash: {hex_tx_hash}"
                                        )
                            except RuntimeError:
                                raise
                            except Exception:
                                pass

                            # Definitely rejected due to nonce collision: retry with refreshed pending nonce
                            if attempt < max_retries - 1:
                                logger.warning(
                                    f"[Bridge] Nonce error for {sender_addr} on attempt {attempt+1}/{max_retries}: {send_err}. "
                                    "Refreshing pending nonce and retrying..."
                                )
                                time.sleep(0.3 * (attempt + 1))
                                continue
                            else:
                                raise
                        else:
                            raise

                    # Wait for receipt
                    receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash)
                    if receipt.status != 1:
                        raise RuntimeError(
                            f"Transaction failed on-chain (status=0). Tx hash: {tx_hash.hex()}"
                        )

                    return {
                        "transaction_hash": tx_hash.hex(),
                        "block_number": receipt.blockNumber,
                        "gas_used": receipt.gasUsed,
                        "status": receipt.status,
                        "from": sender_addr,
                    }

                except RuntimeError:
                    # Semantic contract revert (status=0) must NEVER be retried as a nonce issue
                    raise
                except Exception as loop_err:
                    last_err = loop_err
                    if _is_nonce_or_known_error(loop_err) and attempt < max_retries - 1:
                        logger.warning(
                            f"[Bridge] Nonce collision for {sender_addr} (attempt {attempt+1}/{max_retries}): {loop_err}. Retrying..."
                        )
                        time.sleep(0.3 * (attempt + 1))
                        continue
                    raise

            if last_err:
                raise last_err

    # =========================================================================
    # READ-ONLY VIEW METHODS
    # =========================================================================

    def is_connected(self) -> bool:
        """Check if connected to the Besu node."""
        return bool(self.w3.is_connected())

    def get_chain_id(self) -> int:
        """Get the chain ID from the connected node."""
        return int(self.w3.eth.chain_id)

    def get_contract_address(self) -> str:
        """Get the FLTrustRegistry contract address."""
        return self.contract_address

    def get_current_round(self) -> int:
        """Get the current round number."""
        return int(self.contract.functions.currentRound().call())

    def get_round_phase(self, round_id: int) -> int:
        """Get the integer RoundPhase enum value for a given round."""
        try:
            return int(self.contract.functions.getRoundPhase(round_id).call())
        except Exception:
            return int(self.contract.functions.roundPhase(round_id).call())

    def get_round_phase_name(self, round_id: int) -> str:
        """Get the human-readable string name of the round phase."""
        phase_val = self.get_round_phase(round_id)
        return RoundPhase(phase_val).name

    def has_submitted_hash(self, round_id: int, agent: str) -> bool:
        """Check if an agent has submitted its model hash for a given round."""
        addr = self._resolve_address(agent)
        return bool(self.contract.functions.hasSubmittedHash(round_id, addr).call())

    def get_round_vote_count(self, round_id: int) -> int:
        """Get the number of votes currently recorded on-chain for a round."""
        return int(self.contract.functions.roundVoteCount(round_id).call())

    def get_trust(self, agent: str) -> int:
        """Get the integer trust score (0..1000) for an agent address or name."""
        addr = self._resolve_address(agent)
        return int(self.contract.functions.getTrust(addr).call())

    def get_trust_float(self, agent: str) -> float:
        """Get the normalized trust score (0.000..1.000) for an agent."""
        return self.get_trust(agent) / 1000.0

    def is_excluded(self, agent: str) -> bool:
        """Check if an agent is permanently excluded from consensus."""
        addr = self._resolve_address(agent)
        return bool(self.contract.functions.isExcluded(addr).call())

    def get_round_active_agent_count(self, round_id: int) -> int:
        """Get the snapshotted active agent count for a specific round."""
        return int(self.contract.functions.getRoundActiveAgentCount(round_id).call())

    def get_round_expected_vote_count(self, round_id: int) -> int:
        """Get the expected vote count for a specific round snapshot."""
        return int(self.contract.functions.getRoundExpectedVoteCount(round_id).call())

    def was_active_in_round(self, round_id: int, agent: str) -> bool:
        """Check if an agent was snapshotted as active for a given round."""
        addr = self._resolve_address(agent)
        return bool(self.contract.functions.wasActiveInRound(round_id, addr).call())

    def get_model_hash(self, round_id: int, agent: str) -> bytes:
        """Get the model hash submitted by an agent for a round."""
        addr = self._resolve_address(agent)
        return bytes(self.contract.functions.getModelHash(round_id, addr).call())

    def get_vote(self, round_id: int, voter: str, candidate: str) -> int:
        """Get recorded vote decision (NONE=0, ACCEPT=1, REJECT=2, ABSTAIN=3)."""
        voter_addr = self._resolve_address(voter)
        cand_addr = self._resolve_address(candidate)
        return int(self.contract.functions.getVote(round_id, voter_addr, cand_addr).call())

    def has_voted(self, round_id: int, voter: str, candidate: str) -> bool:
        """Check whether voter has cast a vote for candidate in round_id."""
        voter_addr = self._resolve_address(voter)
        cand_addr = self._resolve_address(candidate)
        return bool(self.contract.functions.hasVoted(round_id, voter_addr, cand_addr).call())

    def get_round_decision(self, round_id: int, candidate: str) -> int:
        """Get consensus result for a candidate in a finalized voting round."""
        cand_addr = self._resolve_address(candidate)
        return int(self.contract.functions.getRoundDecision(round_id, cand_addr).call())

    def is_accepted_for_round(self, round_id: int, candidate: str) -> bool:
        """Check whether candidate was accepted in on-chain consensus for round."""
        cand_addr = self._resolve_address(candidate)
        return bool(self.contract.functions.isAcceptedForRound(round_id, cand_addr).call())

    def get_active_agent_count(self) -> int:
        """Get the current number of non-excluded agents."""
        return int(self.contract.functions.getActiveAgentCount().call())

    def get_expected_vote_count(self) -> int:
        """Get the current expected vote count based on non-excluded agents."""
        return int(self.contract.functions.getExpectedVoteCount().call())

    def get_deployer_address(self) -> str:
        """Get the registered deployer address from the contract."""
        return str(self.contract.functions.deployer().call())

    def get_aggregator_address(self) -> str:
        """Get the registered aggregator address from the contract."""
        return str(self.contract.functions.aggregator().call())

    def get_registered_agents(self) -> List[Dict[str, Any]]:
        """Get metadata for all registered agents."""
        addresses = self.contract.functions.getAgents().call()
        result = []
        for addr in addresses:
            name, is_reg, is_excl = self.contract.functions.agents(addr).call()
            trust = self.contract.functions.getTrust(addr).call()
            result.append({
                "address": addr,
                "name": name,
                "is_registered": is_reg,
                "is_excluded": is_excl,
                "trust": trust,
                "trust_float": trust / 1000.0,
            })
        return result

    def get_round_global_model_hash(self, round_id: int) -> bytes:
        """Get the registered global model hash for a round."""
        return bytes(self.contract.functions.roundGlobalModelHash(round_id).call())

    def get_round_merkle_root(self, round_id: int) -> bytes:
        """Get the registered Merkle root for a round."""
        return bytes(self.contract.functions.roundMerkleRoot(round_id).call())

    # =========================================================================
    # ON-CHAIN TRANSACTION METHODS (EXPLICIT SIGNING, GASPRICE=0)
    # =========================================================================

    def open_round(self, round_id: int) -> Dict[str, Any]:
        """
        Open a new FL round (Phase: HASH_SUBMISSION).
        Must be signed by the Aggregator.
        IDEMPOTENT READ-BACK:
        If round is already open (phase >= HASH_SUBMISSION), return success.
        """
        current_phase = self.get_round_phase(round_id)
        if current_phase >= RoundPhase.HASH_SUBMISSION.value:
            logger.info(
                f"[Bridge] open_round idempotent: round {round_id} already opened in phase {RoundPhase(current_phase).name}."
            )
            return {
                "transaction_hash": "0x" + "00" * 32,
                "block_number": 0,
                "gas_used": 0,
                "status": 1,
                "from": self.aggregator_address or "",
                "idempotent": True,
            }

        priv_key = self._resolve_private_key("aggregator")
        fn = self.contract.functions.openRound(round_id)
        return self._send_signed_transaction(fn, priv_key, gas=300000)

    def submit_model_hash(
        self,
        agent_name: str,
        round_id: int,
        model_hash: Union[str, bytes, bytearray]
    ) -> Dict[str, Any]:
        """
        Submit local model hash for an active registered agent (Phase: HASH_SUBMISSION).
        Must be signed by the submitting agent.
        IDEMPOTENT READ-BACK:
        If hash already submitted:
          - matches requested -> return success (idempotent)
          - differs -> raise ValueError (conflicting hash)
        """
        norm_hash = normalize_bytes32(model_hash)
        agent_addr = self._resolve_address(agent_name)

        if self.contract.functions.hasSubmittedHash(round_id, agent_addr).call():
            existing = bytes(self.contract.functions.getModelHash(round_id, agent_addr).call())
            if existing == norm_hash:
                logger.info(
                    f"[Bridge] submit_model_hash idempotent: {agent_name} r{round_id} already submitted matching hash."
                )
                return {
                    "transaction_hash": "0x" + "00" * 32,
                    "block_number": 0,
                    "gas_used": 0,
                    "status": 1,
                    "from": agent_addr,
                    "idempotent": True,
                }
            else:
                raise ValueError(
                    f"Conflicting model hash already submitted on-chain for {agent_name} r{round_id}: "
                    f"existing 0x{existing.hex()[:16]}... vs new 0x{norm_hash.hex()[:16]}..."
                )

        priv_key = self._resolve_private_key(agent_name)
        fn = self.contract.functions.submitModelHash(round_id, norm_hash)
        return self._send_signed_transaction(fn, priv_key, gas=200000)

    def start_voting(self, round_id: int) -> Dict[str, Any]:
        """
        Transition round from HASH_SUBMISSION to VOTING.
        Requires all active agents in round to have submitted model hashes.
        Must be signed by the Aggregator.
        IDEMPOTENT READ-BACK:
        If phase is already VOTING or later, return success.
        """
        current_phase = self.get_round_phase(round_id)
        if current_phase >= RoundPhase.VOTING.value:
            logger.info(
                f"[Bridge] start_voting idempotent: round {round_id} already in phase {RoundPhase(current_phase).name}."
            )
            return {
                "transaction_hash": "0x" + "00" * 32,
                "block_number": 0,
                "gas_used": 0,
                "status": 1,
                "from": self.aggregator_address or "",
                "idempotent": True,
            }

        priv_key = self._resolve_private_key("aggregator")
        fn = self.contract.functions.startVotingPhase(round_id)
        return self._send_signed_transaction(fn, priv_key, gas=300000)

    def submit_vote(
        self,
        voter_name: str,
        round_id: int,
        candidate_address: str,
        decision: Union[int, str, VoteDecision]
    ) -> Dict[str, Any]:
        """
        Cast peer evaluation vote during VOTING phase.
        Must be signed by the voting agent.
        Decision: 1=ACCEPT, 2=REJECT, 3=ABSTAIN (or string representation).
        IDEMPOTENT READ-BACK:
        If vote already recorded:
          - matches decision -> return success (idempotent)
          - differs -> raise ValueError (conflicting vote)
        """
        if isinstance(decision, str):
            clean_decision = decision.strip().upper()
            if clean_decision not in VoteDecision.__members__:
                raise ValueError(f"Invalid vote decision string '{decision}'. Expected ACCEPT, REJECT, or ABSTAIN.")
            decision_val = int(VoteDecision[clean_decision])
        else:
            decision_val = int(decision)

        if decision_val not in (VoteDecision.ACCEPT, VoteDecision.REJECT, VoteDecision.ABSTAIN):
            raise ValueError(f"Invalid vote decision value {decision_val}. Expected 1, 2, or 3.")

        voter_addr = self._resolve_address(voter_name)
        cand_addr = self._resolve_address(candidate_address)

        if self.contract.functions.hasVoted(round_id, voter_addr, cand_addr).call():
            recorded = int(self.contract.functions.getVote(round_id, voter_addr, cand_addr).call())
            if recorded == decision_val:
                logger.info(
                    f"[Bridge] submit_vote idempotent: {voter_name}->{candidate_address} r{round_id} already recorded."
                )
                return {
                    "transaction_hash": "0x" + "00" * 32,
                    "block_number": 0,
                    "gas_used": 0,
                    "status": 1,
                    "from": voter_addr,
                    "idempotent": True,
                }
            else:
                raise ValueError(
                    f"Conflicting vote already recorded on-chain for {voter_name}->{candidate_address} r{round_id}: "
                    f"existing {recorded} vs new {decision_val}"
                )

        priv_key = self._resolve_private_key(voter_name)
        fn = self.contract.functions.submitVote(round_id, cand_addr, decision_val)
        return self._send_signed_transaction(fn, priv_key, gas=200000)

    def can_finalize_voting(self, round_id: int) -> Dict[str, Any]:
        """
        Diagnostic query to check whether round voting can be finalized on-chain
        (either via full vote set or fault-tolerant quorum).
        """
        if hasattr(self.contract.functions, "canFinalizeVoting"):
            res = self.contract.functions.canFinalizeVoting(round_id).call()
            return {
                "can_finalize": bool(res[0]),
                "received_votes": int(res[1]),
                "expected_votes": int(res[2]),
                "full_vote_set": bool(res[3]),
                "global_quorum_reached": bool(res[4]),
                "candidate_quorums_reached": bool(res[5]),
            }
        else:
            received = self.get_round_vote_count(round_id)
            expected = self.get_round_expected_vote_count(round_id)
            phase = self.get_round_phase(round_id)
            is_voting = (phase == RoundPhase.VOTING.value)
            full = (received == expected and expected > 0)
            return {
                "can_finalize": bool(is_voting and full),
                "received_votes": received,
                "expected_votes": expected,
                "full_vote_set": full,
                "global_quorum_reached": (received * 100 >= expected * 80) if expected > 0 else False,
                "candidate_quorums_reached": full,
            }

    def finalize_voting(self, round_id: int) -> Dict[str, Any]:
        """
        Finalize voting phase and compute on-chain consensus (Phase: VOTING_FINALIZED).
        Evaluates votes, updates trust scores, and applies exclusions.
        Must be signed by the Aggregator.
        IDEMPOTENT READ-BACK:
        If phase is already VOTING_FINALIZED or later, return success.
        """
        current_phase = self.get_round_phase(round_id)
        if current_phase >= RoundPhase.VOTING_FINALIZED.value:
            logger.info(
                f"[Bridge] finalize_voting idempotent: round {round_id} already in phase {RoundPhase(current_phase).name}."
            )
            return {
                "transaction_hash": "0x" + "00" * 32,
                "block_number": 0,
                "gas_used": 0,
                "status": 1,
                "from": self.aggregator_address or "",
                "idempotent": True,
            }

        priv_key = self._resolve_private_key("aggregator")
        fn = self.contract.functions.finalizeVoting(round_id)
        return self._send_signed_transaction(fn, priv_key, gas=1500000)

    def register_global_model_hash(
        self,
        round_id: int,
        global_model_hash: Union[str, bytes, bytearray],
        merkle_root: Union[str, bytes, bytearray]
    ) -> Dict[str, Any]:
        """
        Register synthetic or aggregated global model hash and Merkle root (Phase: GLOBAL_MODEL_REGISTERED).
        Must be signed by the Aggregator.
        IDEMPOTENT READ-BACK:
        If stored global hash and Merkle root match requested -> return success.
        If conflicting non-zero values -> raise ValueError.
        """
        norm_global = normalize_bytes32(global_model_hash)
        norm_merkle = normalize_bytes32(merkle_root)

        stored_global = bytes(self.contract.functions.roundGlobalModelHash(round_id).call())
        stored_merkle = bytes(self.contract.functions.roundMerkleRoot(round_id).call())

        zero_bytes = b"\x00" * 32
        if stored_global == norm_global and stored_merkle == norm_merkle:
            logger.info(
                f"[Bridge] register_global_model_hash idempotent: round {round_id} already registered matching values."
            )
            return {
                "transaction_hash": "0x" + "00" * 32,
                "block_number": 0,
                "gas_used": 0,
                "status": 1,
                "from": self.aggregator_address or "",
                "idempotent": True,
            }
        elif stored_global != zero_bytes or stored_merkle != zero_bytes:
            raise ValueError(
                f"Conflicting non-zero global model hash or Merkle root already registered for round {round_id}."
            )

        priv_key = self._resolve_private_key("aggregator")
        fn = self.contract.functions.registerGlobalModelHash(round_id, norm_global, norm_merkle)
        return self._send_signed_transaction(fn, priv_key, gas=300000)

    def finalize_round(self, round_id: int) -> Dict[str, Any]:
        """
        Finalize round progression (Phase: FINALIZED).
        Must be signed by the Aggregator.
        IDEMPOTENT READ-BACK:
        If round is already FINALIZED, return success.
        """
        current_phase = self.get_round_phase(round_id)
        if current_phase == RoundPhase.FINALIZED.value:
            logger.info(
                f"[Bridge] finalize_round idempotent: round {round_id} already FINALIZED."
            )
            return {
                "transaction_hash": "0x" + "00" * 32,
                "block_number": 0,
                "gas_used": 0,
                "status": 1,
                "from": self.aggregator_address or "",
                "idempotent": True,
            }

        priv_key = self._resolve_private_key("aggregator")
        fn = self.contract.functions.finalizeRound(round_id)
        return self._send_signed_transaction(fn, priv_key, gas=200000)

