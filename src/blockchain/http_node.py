"""Prototype MULTI-PROCESSUS (localhost) : chaque nœud = un processus Python distinct (http.server), avec sa clé (variable d'environnement),
sa copie de la chaîne et son port TCP. Démontre la communication/validation inter-processus sur la boucle locale ; ce N'EST PAS une infrastructure
multi-machines (pas de TLS, pas d'authentification de transport, pas de découverte de pairs) : hors périmètre, documenté dans le README."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .block import Block
from .blockchain import Blockchain, ChainError
from .node import Node, NodeOffline
from .persistence import save_chain
from .signatures import KeyManager
from .transaction import Transaction


def _call(url: str, data: dict | None = None, timeout: float = 5.0) -> dict:
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r: return json.loads(r.read())


class HttpPeer:
    def __init__(self, node_id: str, url: str): self.node_id, self.url = node_id, url
    def propose(self, b: Block) -> dict:
        r = _call(self.url + "/propose", b.to_dict())
        if "error" in r: raise ChainError(r["error"])
        return r
    def commit(self, b: Block) -> str:
        r = _call(self.url + "/commit", b.to_dict())
        if "error" in r: raise ChainError(r["error"])
        return r["status"]
    def submit_tx(self, tx: Transaction): _call(self.url + "/tx", tx.to_dict())
    def blocks(self) -> list[Block]: return [Block.from_dict(b) for b in _call(self.url + "/chain")["blocks"]]
    def status(self) -> dict: return _call(self.url + "/status")


def serve(node: Node, port: int, peers: list[HttpPeer], persist: Path | None):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, obj, code=200):
            b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            if self.path == "/status": return self._send({"node": node.node_id, "height": node.chain.height, "head": node.chain.head.hash, "mempool": len(node.chain.mempool), "valid": node.chain.verify().ok})
            if self.path == "/chain": return self._send({"blocks": [b.to_dict() for b in node.chain.blocks]})
            self._send({"error": "not found"}, 404)
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                if self.path == "/tx": node.receive_tx(Transaction.from_dict(body)); return self._send({"ok": True})
                if self.path == "/propose": return self._send(node.vote(Block.from_dict(body)))
                if self.path == "/commit":
                    st = node.commit(Block.from_dict(body))
                    if st == "NEEDS_SYNC":                                   # rattrapage depuis les pairs
                        for p in peers:
                            try: node.sync_from(p.blocks()); break
                            except (OSError, ChainError): continue
                    if persist and st in ("OK", "NEEDS_SYNC"): save_chain(node.chain, persist)
                    return self._send({"status": st})
                if self.path == "/round":                                    # ce nœud agit comme proposeur
                    b = node.run_round(peers, int(body.get("round", 0)))
                    if persist: save_chain(node.chain, persist)
                    return self._send({"block": b.index if b else None, "hash": b.hash if b else None, "votes": len(b.commit_votes) if b else 0})
                if self.path == "/tamper" and body.get("enable_test_endpoint"):   # DÉMO : falsifie la copie locale (test de détection)
                    node.chain.blocks[body["index"]].transactions[0].payload["tampered"] = True; return self._send({"ok": True})
            except (ChainError, NodeOffline, KeyError, IndexError) as e:
                return self._send({"error": f"{type(e).__name__}: {e}"})
            self._send({"error": "not found"}, 404)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


class ProcessCluster:
    """Lance N processus nœuds (clés transmises UNIQUEMENT via l'environnement du processus fils, jamais écrites dans la chaîne)."""

    def __init__(self, workdir: Path, node_ids: list[str], registry: dict, seeds_b64: dict, quorum: int, base_port: int = 18101, network_id: str = "deeptradesim-multiprocess"):
        self.workdir, self.ids, self.procs, self.port = Path(workdir), node_ids, {}, {i: base_port + k for k, i in enumerate(node_ids)}
        self.registry, self.seeds, self.quorum, self.network_id = registry, seeds_b64, quorum, network_id
        self.peers = {i: HttpPeer(i, f"http://127.0.0.1:{p}") for i, p in self.port.items()}

    def start(self, only: list[str] | None = None):
        import os
        self.workdir.mkdir(parents=True, exist_ok=True); root = Path(__file__).resolve().parents[2]
        (self.workdir / "registry.json").write_text(json.dumps(self.registry))
        for i in only or self.ids:
            env = {**os.environ, KeyManager.env_name(i): self.seeds[i], "PYTHONPATH": str(root)}
            self.procs[i] = subprocess.Popen([sys.executable, "-m", "src.blockchain.http_node", "--id", i, "--ports", json.dumps(self.port), "--quorum", str(self.quorum),
                                               "--network", self.network_id, "--workdir", str(self.workdir)], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.wait_ready(only or self.ids)

    def wait_ready(self, ids, timeout=15):
        t0 = time.time()
        for i in ids:
            while True:
                try: self.peers[i].status(); break
                except OSError:
                    if time.time() - t0 > timeout: raise TimeoutError(f"nœud {i} non démarré")
                    time.sleep(0.1)

    def kill(self, i: str):
        self.procs[i].terminate(); self.procs[i].wait(timeout=5)

    def stop(self):
        for p in self.procs.values():
            if p.poll() is None: p.terminate()
        for p in self.procs.values():
            try: p.wait(timeout=5)
            except Exception: p.kill()


def _main():
    ap = argparse.ArgumentParser(); ap.add_argument("--id"); ap.add_argument("--ports"); ap.add_argument("--quorum", type=int); ap.add_argument("--network"); ap.add_argument("--workdir")
    a = ap.parse_args(); ports = json.loads(a.ports); wd = Path(a.workdir); registry = json.loads((wd / "registry.json").read_text()); ids = list(ports)
    km = KeyManager(); km.load(a.id)                                         # clé privée lue depuis DTS_KEY_<ID> (jamais en argument de ligne de commande)
    persist = wd / f"{a.id}_chain.json"
    node = Node(a.id, Blockchain(a.network, ids, registry, ids, a.quorum, km))
    peers = [HttpPeer(i, f"http://127.0.0.1:{p}") for i, p in ports.items() if i != a.id]
    serve(node, ports[a.id], peers, persist)


if __name__ == "__main__":
    _main()
