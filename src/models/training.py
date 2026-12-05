"""Boucle d'entraînement explicite (forward -> loss -> backward -> clipping -> step) avec early stopping sur Validation.

Le TEST n'apparaît jamais ici : `train_model` ne reçoit que Train et Validation.
"""
from __future__ import annotations

import copy
import json
import platform
import random
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset


def set_seed(seed: int) -> None:
    """Fixe les graines Python, NumPy et PyTorch (CPU/CUDA)."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True, warn_only=True)


def get_device(preference: str = "auto") -> torch.device:
    """'auto' : CUDA si détecté ET utilisable, sinon CPU. Toute erreur CUDA retombe sur CPU."""
    if preference not in ("auto", "cpu", "cuda"):
        raise ValueError("device doit être 'auto', 'cpu' ou 'cuda'.")
    if preference != "cpu":
        try:
            if torch.cuda.is_available():
                torch.zeros(1, device="cuda")  # test réel d'allocation
                return torch.device("cuda")
        except Exception:  # noqa: BLE001 - fallback CPU volontaire
            pass
    return torch.device("cpu")


def environment_info(device: torch.device) -> dict:
    import matplotlib, pandas, sklearn  # noqa: E401
    return {"python": platform.python_version(), "platform": platform.platform(), "torch": torch.__version__,
            "numpy": np.__version__, "pandas": pandas.__version__, "scikit_learn": sklearn.__version__,
            "matplotlib": matplotlib.__version__, "device": str(device), "cuda_available": bool(torch.cuda.is_available()),
            "torch_num_threads": torch.get_num_threads()}


def make_loader(X: np.ndarray, y: np.ndarray, batch_size: int, shuffle: bool = False, seed: int = 0) -> DataLoader:
    """DataLoader float32 sur CPU (les batchs sont envoyés au device un par un, pas tout le dataset)."""
    Xt = torch.as_tensor(X, dtype=torch.float32)
    yt = torch.as_tensor(y, dtype=torch.float32).reshape(-1, 1)
    gen = torch.Generator().manual_seed(seed)
    return DataLoader(TensorDataset(Xt, yt), batch_size=batch_size, shuffle=shuffle, generator=gen, drop_last=False)


@torch.no_grad()
def evaluate_loss(model: nn.Module, loader: DataLoader, criterion: nn.Module, device: torch.device) -> float:
    """Loss moyenne (pondérée par la taille des batchs) en mode évaluation, sans gradient."""
    model.eval()
    total, n = 0.0, 0
    for xb, yb in loader:
        xb, yb = xb.to(device), yb.to(device)
        total += criterion(model(xb), yb).item() * len(xb)
        n += len(xb)
    return total / n


@torch.no_grad()
def predict(model: nn.Module, X: np.ndarray, device: torch.device, batch_size: int = 256) -> np.ndarray:
    """Prédictions (n,) dans l'ordre des séquences, model.eval() + torch.no_grad()."""
    model.eval()
    out = []
    for i in range(0, len(X), batch_size):
        xb = torch.as_tensor(X[i:i + batch_size], dtype=torch.float32, device=device)
        out.append(model(xb).squeeze(-1).cpu().numpy())
    return np.concatenate(out).astype(np.float64)


def train_model(model: nn.Module, train_loader: DataLoader, val_loader: DataLoader, *, learning_rate: float = 1e-3,
                weight_decay: float = 0.0, max_epochs: int = 100, patience: int = 10, min_delta: float = 0.0,
                gradient_clip_norm: float | None = 1.0, device: torch.device | None = None,
                checkpoint_path: str | Path | None = None, checkpoint_meta: dict | None = None, verbose: bool = True,
                criterion: nn.Module | None = None, optimizer: torch.optim.Optimizer | None = None,
                scheduler_factory=None, track_param_grads: bool = False):
    """Entraîne `model` (MSE + Adam) ; early stopping sur la loss Validation ; recharge le MEILLEUR checkpoint.

    Étape 04 (options rétro-compatibles) : `criterion` (défaut MSE), `optimizer` (défaut Adam), `scheduler_factory`
    (optimizer -> ReduceLROnPlateau, piloté par la MSE Validation), `track_param_grads` (norme de gradient par paramètre).
    Le checkpoint et l'early stopping reposent TOUJOURS sur la MSE Validation (métrique commune à toutes les loss).

    Retourne (model, history) ; history = liste de dicts par epoch + clés 'best_epoch', 'best_val_loss', 'stopped_epoch'.
    """
    device = device or torch.device("cpu")
    model.to(device)
    mse = nn.MSELoss()
    criterion = criterion or mse
    optimizer = optimizer or torch.optim.Adam(model.parameters(), lr=learning_rate, weight_decay=weight_decay)
    scheduler = scheduler_factory(optimizer) if scheduler_factory else None
    rows, best_val, best_epoch, best_state, wait = [], float("inf"), 0, None, 0
    t0 = time.time()
    for epoch in range(1, max_epochs + 1):
        model.train()                                        # 1. mode entraînement
        run_loss, n_seen, grad_norms, pg = 0.0, 0, [], {}
        for xb, yb in train_loader:                          # 2. mini-batchs (ordre chronologique si shuffle=False)
            xb, yb = xb.to(device), yb.to(device)
            optimizer.zero_grad()                            # 3. remet les gradients à zéro
            predictions = model(xb)                          # 4. forward pass : prédictions (batch, 1)
            loss = criterion(predictions, yb)                # 5. MSE entre prédictions et targets
            if not torch.isfinite(loss):
                raise FloatingPointError(f"Loss non finie à l'epoch {epoch}.")
            loss.backward()                                  # 6. rétropropagation (BPTT) : gradients des paramètres
            if gradient_clip_norm:                           # 7. clipping APRÈS backward et AVANT step
                gn = nn.utils.clip_grad_norm_(model.parameters(), max_norm=gradient_clip_norm)
            else:
                gn = torch.norm(torch.stack([p.grad.norm() for p in model.parameters() if p.grad is not None]))
            if not torch.isfinite(gn):
                raise FloatingPointError(f"Gradient non fini à l'epoch {epoch}.")
            grad_norms.append(float(gn))                     # norme AVANT clipping
            if track_param_grads:  # le clipping a déjà modifié p.grad : on utilise la norme globale avant clipping pour l'échelle
                for n_, p_ in model.named_parameters():
                    if p_.grad is not None:
                        pg.setdefault(n_, []).append(float(p_.grad.norm()))
            optimizer.step()                                 # 8. Adam met à jour les poids
            run_loss += loss.item() * len(xb)
            n_seen += len(xb)
        train_eval = evaluate_loss(model, train_loader, criterion, device)  # 9. évaluations en eval()/no_grad()
        val_crit = evaluate_loss(model, val_loader, criterion, device)
        val_loss = evaluate_loss(model, val_loader, mse, device) if criterion is not mse else val_crit  # MSE Validation
        if criterion is not mse:
            train_eval_mse = evaluate_loss(model, train_loader, mse, device)
        else:
            train_eval_mse = train_eval
        rows.append({"epoch": epoch, "train_loss_running": run_loss / n_seen, "train_loss": train_eval_mse,
                     "val_loss": val_loss, "train_criterion_loss": train_eval, "val_criterion_loss": val_crit,
                     "lr": optimizer.param_groups[0]["lr"], "grad_norm_mean": float(np.mean(grad_norms)),
                     "grad_norm_max": float(np.max(grad_norms)),
                     **{f"gn/{k}": float(np.mean(v)) for k, v in pg.items()}})
        if scheduler is not None:
            scheduler.step(val_loss)
        improved = val_loss < best_val - min_delta
        if improved:
            best_val, best_epoch, wait = val_loss, epoch, 0
            best_state = copy.deepcopy(model.state_dict())
            if checkpoint_path is not None:
                Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
                torch.save({"state_dict": best_state, "epoch": epoch, "val_loss": val_loss,
                            "model_config": getattr(model, "config", {}), "meta": checkpoint_meta or {}}, checkpoint_path)
        else:
            wait += 1
        if verbose and (epoch == 1 or epoch % 5 == 0 or improved and epoch < 5):
            print(f"epoch {epoch:3d} | train {train_eval:.6e} | val {val_loss:.6e} | best {best_val:.6e} (ep {best_epoch})")
        if wait >= patience:
            if verbose:
                print(f"Early stopping à l'epoch {epoch} (patience={patience}, meilleur epoch={best_epoch}).")
            break
    # Restauration du meilleur modèle (selon Validation, pas le dernier epoch)
    if checkpoint_path is not None:
        model.load_state_dict(torch.load(checkpoint_path, map_location=device, weights_only=False)["state_dict"])
    else:
        model.load_state_dict(best_state)
    summary = {"best_epoch": best_epoch, "best_val_loss": best_val, "stopped_epoch": rows[-1]["epoch"],
               "epochs_run": len(rows), "early_stopped": rows[-1]["epoch"] < max_epochs,
               "train_seconds": round(time.time() - t0, 2)}
    return model, {"epochs": rows, **summary}


def run_experiment(cfg: dict, kind: str, sets: dict, n_features: int, device: torch.device, root: str | Path,
                   verbose: bool = True):
    """Lance une expérience complète (LSTM ou GRU) à partir de la configuration. Sauvegarde checkpoint, config, historique.

    `sets` = {'train','validation'(, 'test')} de SequenceSet ; seuls Train et Validation sont utilisés pour entraîner.
    """
    from . import MODELS
    root = Path(root)
    tcfg, mcfg = cfg["training"], cfg["models"][kind]
    set_seed(cfg["seed"])
    model = MODELS[kind](n_features=n_features, **mcfg)
    tr = make_loader(sets["train"].X, sets["train"].y, tcfg["batch_size"], tcfg["shuffle_train"], cfg["seed"])
    va = make_loader(sets["validation"].X, sets["validation"].y, 256, False, cfg["seed"])
    ckpt = root / cfg["paths"]["models_dir"] / kind / "best_model.pt"
    exact_cfg = {"kind": kind, "seed": cfg["seed"], "lookback_window": cfg["data"]["lookback_window"],
                 "n_features": n_features, "model": mcfg, "training": tcfg, "device": str(device),
                 "n_parameters": model.count_parameters()}
    model, hist = train_model(model, tr, va, learning_rate=tcfg["learning_rate"], weight_decay=tcfg["weight_decay"],
                              max_epochs=tcfg["max_epochs"], patience=tcfg["patience"], min_delta=tcfg["min_delta"],
                              gradient_clip_norm=tcfg["gradient_clip_norm"], device=device, checkpoint_path=ckpt,
                              checkpoint_meta=exact_cfg, verbose=verbose)
    out_dir = root / cfg["paths"]["outputs_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (root / cfg["paths"]["models_dir"] / kind / "config.json").write_text(json.dumps(exact_cfg, indent=2))
    (out_dir / f"{kind}_config.json").write_text(json.dumps(exact_cfg, indent=2))
    import pandas as pd
    pd.DataFrame(hist["epochs"]).to_csv(out_dir / f"{kind}_history.csv", index=False)
    return model, hist, exact_cfg
