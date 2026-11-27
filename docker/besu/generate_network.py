"""
FL-IDS-IoT Besu QBFT Network Generator.
Generates 4 validator keys, 5 FL agent keys, 1 deployer, 1 aggregator.
Uses OFFICIAL Besu Docker for QBFT extraData (NO manual fallback).
All keys are TEST-ONLY.

Public network data is saved to network_config.json.
Private test keys are separated into secrets/test_accounts.json.
Environment variables are saved to .env for docker-compose.

IDEMPOTENT: refuses to overwrite existing keys unless --force-reset.
"""
import os
import sys
import json
import subprocess
from pathlib import Path
from eth_account import Account
from eth_keys import keys as eth_keys

BASE = Path(__file__).parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config.paths import assert_inside_v2  # noqa: E402
assert_inside_v2(BASE)   # garde d'ecriture de la v2 : toutes les ecritures de ce script sont sous BASE
BESU_VERSION = "24.12.2"
CHAIN_ID = 1337

def check_existing():
    """Check if network was already generated."""
    existing = []
    for i in range(1, 5):
        key_file = BASE / f"validator{i}" / "key"
        if key_file.exists():
            existing.append(str(key_file))
    for fname in ["genesis.json", "network_config.json", ".env"]:
        fpath = BASE / fname
        if fpath.exists():
            existing.append(str(fpath))
    sec_file = BASE / "secrets" / "test_accounts.json"
    if sec_file.exists():
        existing.append(str(sec_file))
    return existing

def generate_account(label):
    """Generate an Ethereum test account."""
    acct = Account.create(f"pfe-test-{label}-{os.urandom(8).hex()}")
    return {
        "label": label,
        "address": acct.address,
        "private_key": acct.key.hex()
    }

def generate_extra_data_official(validator_addresses):
    """
    Generate QBFT extraData using OFFICIAL Besu rlp encode.
    NO fallback. If this fails, the script terminates with error.
    """
    to_encode = sorted(validator_addresses)
    to_encode_file = BASE / "toEncode.json"
    to_encode_file.write_text(json.dumps(to_encode, indent=2))

    print(f"  Running: docker run hyperledger/besu:{BESU_VERSION} rlp encode --type=QBFT_EXTRA_DATA")

    result = subprocess.run([
        "docker", "run", "--rm",
        "-v", f"{BASE.resolve().as_posix()}:/work",
        "-w", "/work",
        f"hyperledger/besu:{BESU_VERSION}",
        "rlp", "encode",
        "--from=/work/toEncode.json",
        "--type=QBFT_EXTRA_DATA"
    ], capture_output=True, text=True, timeout=120)

    if result.returncode != 0:
        print(f"\n  FATAL ERROR: Besu rlp encode failed!")
        print(f"  stderr: {result.stderr}")
        print(f"  Ensure Docker is running and image hyperledger/besu:{BESU_VERSION} is available.")
        print(f"  Try: docker pull hyperledger/besu:{BESU_VERSION}")
        sys.exit(1)

    extra_data = result.stdout.strip()
    if not extra_data.startswith("0x"):
        extra_data = "0x" + extra_data

    # Cleanup temp file
    to_encode_file.unlink(missing_ok=True)

    return extra_data

def main():
    # Check for --force-reset flag
    force = "--force-reset" in sys.argv

    # IDEMPOTENT CHECK
    existing = check_existing()
    if existing and not force:
        print("=" * 60)
        print("NETWORK ALREADY GENERATED. Existing files found:")
        for f in existing:
            print(f"  {f}")
        print("\nTo regenerate, run: python generate_network.py --force-reset")
        print("WARNING: --force-reset will DELETE all existing keys and data!")
        print("=" * 60)
        sys.exit(0)

    if force and existing:
        print("FORCE RESET: Deleting existing network files...")
        import shutil
        for i in range(1, 5):
            d = BASE / f"validator{i}"
            if d.exists():
                shutil.rmtree(d)
        for f in ["genesis.json", "network_config.json", "toEncode.json", ".env", ".env.besu", "contract_deployed.json"]:
            p = BASE / f
            if p.exists():
                p.unlink()
        sec = BASE / "secrets" / "test_accounts.json"
        if sec.exists():
            sec.unlink()

    print("=" * 60)
    print("FL-IDS-IoT Besu QBFT Network Generator")
    print("TEST KEYS ONLY - DO NOT USE IN PRODUCTION")
    print(f"Besu Version: {BESU_VERSION}")
    print("=" * 60)

    # 1. Generate 4 validator accounts
    print("\n[1/7] Generating 4 QBFT validator keys...")
    validators = []
    for i in range(1, 5):
        acct = generate_account(f"validator-{i}")
        acct["name"] = f"validator{i}"
        validators.append(acct)

        key_dir = BASE / f"validator{i}"
        data_dir = key_dir / "data"
        key_dir.mkdir(exist_ok=True)
        data_dir.mkdir(exist_ok=True)

        pk = acct["private_key"]
        if pk.startswith("0x"):
            pk = pk[2:]
        (key_dir / "key").write_text(pk)

        print(f"  {acct['name']}: {acct['address']}")

    # 2. Generate 5 FL agent accounts
    print("\n[2/7] Generating 5 FL agent keys...")
    agent_names = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
    fl_agents = []
    for name in agent_names:
        acct = generate_account(f"agent-{name}")
        acct["name"] = name
        fl_agents.append(acct)
        print(f"  {name}: {acct['address']}")

    # 3. Generate deployer account (deployment only)
    print("\n[3/7] Generating deployer key (deployment only)...")
    deployer = generate_account("deployer")
    print(f"  deployer: {deployer['address']}")

    # 4. Generate aggregator account (FL protocol orchestrator)
    print("\n[4/7] Generating aggregator key (FL orchestrator)...")
    aggregator = generate_account("aggregator")
    print(f"  aggregator: {aggregator['address']}")

    # 5. Generate QBFT extraData (OFFICIAL Besu method, NO fallback)
    print("\n[5/7] Generating QBFT extraData (official Besu rlp encode)...")
    validator_addresses = [v["address"] for v in validators]
    extra_data = generate_extra_data_official(validator_addresses)
    print(f"  extraData generated ({len(extra_data)} chars)")

    # 6. Generate genesis.json
    print("\n[6/7] Writing genesis.json...")
    alloc = {}
    # Deployer: 1000 ETH
    alloc[deployer["address"].lower()[2:]] = {
        "balance": "0x3635c9adc5dea00000"
    }
    # Aggregator: 1000 ETH
    alloc[aggregator["address"].lower()[2:]] = {
        "balance": "0x3635c9adc5dea00000"
    }
    # Each FL agent: 100 ETH
    for agent in fl_agents:
        alloc[agent["address"].lower()[2:]] = {
            "balance": "0x56bc75e2d63100000"
        }

    genesis = {
        "config": {
            "chainId": CHAIN_ID,
            "berlinBlock": 0,
            "qbft": {
                "blockperiodseconds": 2,
                "epochlength": 30000,
                "requesttimeoutseconds": 4
            }
        },
        "nonce": "0x0",
        "timestamp": "0x0",
        "extraData": extra_data,
        "gasLimit": "0x1fffffffffffff",
        "difficulty": "0x1",
        "mixHash": "0x63746963616c2062797a616e74696e65206661756c7420746f6c6572616e6365",
        "coinbase": "0x0000000000000000000000000000000000000000",
        "alloc": alloc
    }

    (BASE / "genesis.json").write_text(json.dumps(genesis, indent=2))

    # 7. Generate bootnode enode + standard .env
    print("\n[7/7] Generating bootnode enode and .env...")
    v1_key = validators[0]["private_key"]
    if v1_key.startswith("0x"):
        v1_key = v1_key[2:]
    pk_obj = eth_keys.PrivateKey(bytes.fromhex(v1_key))
    public_hex = pk_obj.public_key.to_hex()[2:]
    bootnode_enode = f"enode://{public_hex}@10.78.0.11:30303"   # v2 : reseau pfe-v2-besu-net

    # Write standard .env (resolved by docker compose)
    env_content = f"BOOTNODE_ENODE={bootnode_enode}\n"
    (BASE / ".env").write_text(env_content)
    print(f"  .env written (BOOTNODE_ENODE)")

    # Ensure secrets directory exists and write private test keys
    secrets_dir = BASE / "secrets"
    secrets_dir.mkdir(exist_ok=True)
    secrets_data = {
        "note": "TEST KEYS ONLY - DO NOT USE IN PRODUCTION",
        "fl_agents": [
            {"name": a["name"], "address": a["address"], "private_key": a["private_key"]}
            for a in fl_agents
        ],
        "deployer": {
            "address": deployer["address"],
            "private_key": deployer["private_key"]
        },
        "aggregator": {
            "address": aggregator["address"],
            "private_key": aggregator["private_key"]
        }
    }
    (secrets_dir / "test_accounts.json").write_text(json.dumps(secrets_data, indent=2))
    print("  secrets/test_accounts.json written (private test keys)")

    # Save public config only
    public_config = {
        "note": "PUBLIC TEST CONFIGURATION - NO SECRETS",
        "besu_version": BESU_VERSION,
        "chain_id": CHAIN_ID,
        "validators": [
            {"name": v["name"], "address": v["address"]}
            for v in validators
        ],
        "fl_agents": [
            {"name": a["name"], "address": a["address"]}
            for a in fl_agents
        ],
        "deployer": {
            "address": deployer["address"]
        },
        "aggregator": {
            "address": aggregator["address"]
        },
        "bootnode_enode": bootnode_enode
    }

    (BASE / "network_config.json").write_text(json.dumps(public_config, indent=2))
    print("  network_config.json written (public data only)")

    print("\n" + "=" * 60)
    print("NETWORK GENERATION COMPLETE")
    print(f"  4 validators | 5 FL agents | 1 deployer | 1 aggregator")
    print(f"  Besu {BESU_VERSION} | QBFT | Chain ID {CHAIN_ID}")
    print("=" * 60)

if __name__ == "__main__":
    main()
