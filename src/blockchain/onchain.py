"""Pont OPTIONNEL vers le contrat contracts/AuditRegistry.sol. Aucune dépendance obligatoire : web3/eth-tester sont importés à la demande.

Backends :
  * `deploy_in_memory()` : EVM en mémoire (eth-tester + py-evm) — exécute RÉELLEMENT le bytecode compilé (solc 0.8.26) mais ce N'EST PAS un réseau public.
  * `connect_testnet(rpc_url, address)` : testnet Ethereum UNIQUEMENT si RPC_URL + clé de test (variable d'environnement DTS_ETH_PRIVATE_KEY) sont fournis.
    Aucun déploiement testnet n'a été réalisé dans ce livrable (pas d'accès réseau/compte de test) — voir README.
Jamais de fonds réels : utiliser exclusivement un testnet et des ETH de test."""
from __future__ import annotations

import json
from pathlib import Path

BUILD = Path(__file__).resolve().parents[2] / "contracts" / "build"


def b32(hex_digest: str) -> bytes:
    return bytes.fromhex(hex_digest)


class AuditRegistryClient:
    def __init__(self, w3, contract, account):
        self.w3, self.c, self.account = w3, contract, account

    def _tx(self, fn): return self.w3.eth.wait_for_transaction_receipt(fn.transact({"from": self.account}))
    def register_report(self, sha256_hex: str, experiment_id: str, kind: str): return self._tx(self.c.functions.registerReport(b32(sha256_hex), experiment_id, kind))
    def register_experiment(self, experiment_id: str, config_hash: str): return self._tx(self.c.functions.registerExperiment(experiment_id, b32(config_hash)))
    def anchor_head(self, height: int, head_hash: str): return self._tx(self.c.functions.anchorChainHead(height, b32(head_hash)))
    def verify(self, sha256_hex: str) -> dict:
        e, reg, ts, exp, kind = self.c.functions.verifyReport(b32(sha256_hex)).call()
        return {"exists": e, "registrar": reg, "timestamp": ts, "experiment_id": exp, "kind": kind}


def deploy_in_memory() -> tuple[AuditRegistryClient, list]:
    from eth_tester import EthereumTester
    from web3 import Web3
    from web3.providers.eth_tester import EthereumTesterProvider
    w3 = Web3(EthereumTesterProvider(EthereumTester())); accts = w3.eth.accounts
    abi = json.loads((BUILD / "AuditRegistry.abi.json").read_text()); code = (BUILD / "AuditRegistry.bin").read_text().strip()
    ct = w3.eth.contract(abi=abi, bytecode=code); rc = w3.eth.wait_for_transaction_receipt(ct.constructor().transact({"from": accts[0]}))
    return AuditRegistryClient(w3, w3.eth.contract(address=rc.contractAddress, abi=abi), accts[0]), accts
