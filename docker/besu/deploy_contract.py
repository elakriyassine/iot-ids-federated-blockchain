"""
FLTrustRegistry Contract Deployment Script.
Signs transaction explicitly with DEPLOYER account (separate from Aggregator).
Compiles FLTrustRegistry.sol and deploys it to the Besu QBFT network.
Verifies contract.deployer() and contract.aggregator() post-deployment.
Saves deployed address and ABI to contract_deployed.json.
"""
import sys
import json
from pathlib import Path
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware
from eth_account import Account
from solcx import compile_standard, install_solc

BASE = Path(__file__).parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config.paths import assert_inside_v2  # noqa: E402
RPC_URL = "http://localhost:18545"
SOLC_VERSION = "0.8.19"

def main():
    # --sortie <fichier> (un contrat neuf par scenario, ecrit dans docker/output/run_<scenario>/)
    sortie = Path(sys.argv[sys.argv.index("--sortie") + 1]).resolve() if "--sortie" in sys.argv else BASE / "contract_deployed.json"
    print("=" * 60)
    print("FLTrustRegistry Deployment (Deployer Signed)")
    print("=" * 60)

    # 1. Connect to node
    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    if not w3.is_connected():
        print(f"FATAL: Cannot connect to Besu node at {RPC_URL}")
        sys.exit(1)

    chain_id = w3.eth.chain_id
    print(f"Connected to Besu (Chain ID: {chain_id})")

    # 2. Load configurations and secrets
    config_file = BASE / "network_config.json"
    secrets_file = BASE / "secrets" / "test_accounts.json"

    if not config_file.exists() or not secrets_file.exists():
        print("FATAL: network_config.json or secrets/test_accounts.json missing.")
        print("Run generate_network.py first.")
        sys.exit(1)

    with open(config_file) as f:
        config = json.load(f)
    with open(secrets_file) as f:
        secrets = json.load(f)

    deployer_key = secrets["deployer"]["private_key"]
    deployer_acct = Account.from_key(deployer_key)
    deployer_addr = deployer_acct.address

    agg_addr = config["aggregator"]["address"]
    agent_addrs = [a["address"] for a in config["fl_agents"]]
    agent_names = [a["name"] for a in config["fl_agents"]]

    print(f"Deployer account: {deployer_addr}")
    print(f"Aggregator account: {agg_addr}")
    print(f"Agents ({len(agent_addrs)}): {', '.join(agent_names)}")

    # 3. Compile contract
    print(f"\nCompiling FLTrustRegistry.sol using solc {SOLC_VERSION}...")
    install_solc(SOLC_VERSION)
    sol_file = BASE / "contracts" / "FLTrustRegistry.sol"
    with open(sol_file, "r", encoding="utf-8") as f:
        source = f.read()

    compiled = compile_standard({
        "language": "Solidity",
        "sources": {"FLTrustRegistry.sol": {"content": source}},
        "settings": {
            "outputSelection": {
                "*": {"*": ["abi", "evm.bytecode"]}
            }
        }
    }, solc_version=SOLC_VERSION)

    contract_data = compiled["contracts"]["FLTrustRegistry.sol"]["FLTrustRegistry"]
    abi = contract_data["abi"]
    bytecode = contract_data["evm"]["bytecode"]["object"]

    # 4. Build and sign deployment transaction explicitly
    print("\nDeploying contract with deployer signature...")
    Contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    nonce = w3.eth.get_transaction_count(deployer_addr, "pending")

    construct_txn = Contract.constructor(agent_addrs, agent_names, agg_addr).build_transaction({
        "from": deployer_addr,
        "nonce": nonce,
        "gas": 5000000,
        "gasPrice": 0,
        "chainId": chain_id
    })

    signed_txn = w3.eth.account.sign_transaction(construct_txn, deployer_key)
    tx_hash = w3.eth.send_raw_transaction(signed_txn.raw_transaction)
    print(f"Transaction sent: {tx_hash.hex()}")
    print("Waiting for transaction receipt...")

    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    contract_addr = receipt.contractAddress
    print(f"Contract deployed at: {contract_addr} (Block: {receipt.blockNumber}, Gas: {receipt.gasUsed})")

    # 5. Verify deployment state on-chain
    print("\nVerifying on-chain contract state...")
    contract = w3.eth.contract(address=contract_addr, abi=abi)
    onchain_deployer = contract.functions.deployer().call()
    onchain_aggregator = contract.functions.aggregator().call()

    print(f"  contract.deployer():   {onchain_deployer}")
    print(f"  contract.aggregator(): {onchain_aggregator}")

    assert onchain_deployer.lower() == deployer_addr.lower(), (
        f"Mismatch: deployer is {onchain_deployer}, expected {deployer_addr}"
    )
    assert onchain_aggregator.lower() == agg_addr.lower(), (
        f"Mismatch: aggregator is {onchain_aggregator}, expected {agg_addr}"
    )
    assert contract.functions.getActiveAgentCount().call() == 5, "Expected 5 active agents"
    assert contract.functions.getExpectedVoteCount().call() == 20, "Expected 20 expected votes (5*4)"

    print("  Verification: SUCCESS (Deployer and Aggregator confirmed)")

    # 6. Save deployed artifacts
    output_data = {
        "contract_address": contract_addr,
        "deployer": deployer_addr,
        "aggregator": agg_addr,
        "block_number": receipt.blockNumber,
        "transaction_hash": tx_hash.hex(),
        "abi": abi
    }
    deployed_file = assert_inside_v2(sortie)
    deployed_file.parent.mkdir(parents=True, exist_ok=True)
    with open(deployed_file, "w") as f:
        json.dump(output_data, f, indent=2)
    print(f"\nDeployment info saved to {deployed_file.name}")

    print("=" * 60)
    print("DEPLOYMENT COMPLETED SUCCESSFULLY")
    print("=" * 60)

if __name__ == "__main__":
    main()
