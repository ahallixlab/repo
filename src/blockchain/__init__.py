"""Étape 07 — Blockchain permissionnée + audit décentralisé (simulation multi-nœuds / prototype multi-processus localhost)."""
from .blockchain import Blockchain, ChainError
from .block import Block
from .transaction import Transaction
from .signatures import KeyManager
from .validation import VerificationReport, verify_chain, verify_block
from .audit_layer import BlockchainAuditLayer, DualLedger

__all__ = ["Blockchain", "ChainError", "Block", "Transaction", "KeyManager", "VerificationReport", "verify_chain", "verify_block",
           "BlockchainAuditLayer", "DualLedger"]
