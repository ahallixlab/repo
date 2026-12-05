"""Étape 04 : campagne d'optimisation (optimiseurs, batch, loss, lr, normalisation, régularisation) + diagnostic BPTT.

Règle d'or : TOUT le réglage se fait sur la Validation. `run_config` ne reçoit que Train/Validation.
Métrique de comparaison commune à toutes les loss : MSE Validation du meilleur checkpoint.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import yaml
from torch import nn

from . import MODELS
from .evaluation import regression_metrics
from .sequences import build_all_sequences, load_stage2_history
from .training import get_device, make_loader, predict, set_seed, train_model


def make_criterion(name: str, huber_delta: float) -> nn.Module:
    """MSE, MAE (L1) ou Huber (quadratique si |erreur| <= delta, linéaire au-delà : robuste aux queues épaisses)."""
    return {"mse": lambda: nn.MSELoss(), "mae": lambda: nn.L1Loss(), "huber": lambda: nn.HuberLoss(delta=huber_delta)}[name]()


def make_optimizer(model: nn.Module, spec: dict) -> torch.optim.Optimizer:
    p, lr, wd = model.parameters(), spec["lr"], spec["weight_decay"]
    if spec["optimizer"] == "sgd":
        return torch.optim.SGD(p, lr=lr, momentum=spec["momentum"], weight_decay=wd)
    if spec["optimizer"] == "adam":
        return torch.optim.Adam(p, lr=lr, weight_decay=wd)          # weight decay = pénalité L2 couplée au gradient
    if spec["optimizer"] == "adamw":
        return torch.optim.AdamW(p, lr=lr, weight_decay=wd)         # weight decay découplé de l'adaptation d'Adam
    raise ValueError(spec["optimizer"])


def scheduler_factory(spec: dict):
    if spec.get("scheduler") == "plateau":
        return lambda opt: torch.optim.lr_scheduler.ReduceLROnPlateau(opt, mode="min", factor=0.5, patience=4)
    return None


def load_cfg(root) -> dict:
    return yaml.safe_load((Path(root) / "config" / "optimization.yaml").read_text())


class SeqCache:
    """Séquences Train/Validation par lookback (le Test n'est jamais exposé ici)."""
    def __init__(self, root, processed_dir="data/processed"):
        self.history, self.cols, _ = load_stage2_history(root, processed_dir)
        self._c = {}

    def get(self, lookback: int) -> dict:
        if lookback not in self._c:
            sets, _ = build_all_sequences(self.history, self.cols, lookback)
            self._c[lookback] = {k: sets[k] for k in ("train", "validation")}
        return self._c[lookback]


def run_config(kind: str, spec: dict, seed: int, sets: dict, device, budget: dict, ckpt=None, track=False, verbose=False):
    """Entraîne un modèle selon `spec`. Retourne (model, result dict, history)."""
    set_seed(seed)
    mc = {k: spec[k] for k in ("hidden_size", "num_layers", "dropout", "norm", "head_dropout")}
    model = MODELS[kind](n_features=sets["train"].X.shape[-1], **mc)
    delta = float(np.std(sets["train"].y))
    tr = make_loader(sets["train"].X, sets["train"].y, spec["batch_size"], False, seed)
    va = make_loader(sets["validation"].X, sets["validation"].y, 256, False, seed)
    model, h = train_model(model, tr, va, learning_rate=spec["lr"], weight_decay=spec["weight_decay"],
                           max_epochs=budget["max_epochs"], patience=budget["patience"], gradient_clip_norm=spec["clip"],
                           device=device, checkpoint_path=ckpt, checkpoint_meta={"kind": kind, "spec": spec, "seed": seed},
                           verbose=verbose, criterion=make_criterion(spec["loss"], delta),
                           optimizer=make_optimizer(model, spec), scheduler_factory=scheduler_factory(spec),
                           track_param_grads=track)
    ep = h["epochs"][h["best_epoch"] - 1]
    vm = regression_metrics(sets["validation"].y, predict(model, sets["validation"].X, device))
    res = {"kind": kind, "seed": seed, "val_mse": h["best_val_loss"], "val_mae": vm["mae"], "val_r2": vm["r2"],
           "val_da": vm["directional_accuracy"], "train_mse_at_best": ep["train_loss"],
           "gap_val_minus_train": h["best_val_loss"] - ep["train_loss"], "best_epoch": h["best_epoch"],
           "epochs_run": h["epochs_run"], "train_seconds": h["train_seconds"],
           "grad_norm_mean": float(np.mean([r["grad_norm_mean"] for r in h["epochs"]])),
           "grad_norm_max": float(np.max([r["grad_norm_max"] for r in h["epochs"]])),
           "val_mse_last_epoch": h["epochs"][-1]["val_loss"]}
    return model, res, h


def experiment_list(cfg: dict) -> list[tuple[str, str, dict]]:
    """[(factor, level, spec)] ; la base est incluse une fois ('base','base')."""
    out = [("base", "base", copy.deepcopy(cfg["base"]))]
    for f, levels in cfg["factors"].items():
        for lv, over in levels.items():
            out.append((f, str(lv), {**cfg["base"], **over}))
    return out


def run_sweep(root, kinds=("lstm", "gru"), log=print) -> pd.DataFrame:
    """Campagne complète, reprenable (résultats ajoutés au CSV au fur et à mesure)."""
    root = Path(root); cfg = load_cfg(root)
    out = root / cfg["paths"]["outputs_dir"]; out.mkdir(parents=True, exist_ok=True)
    path = out / "sweep_results.csv"
    done = pd.read_csv(path) if path.exists() else pd.DataFrame()
    seen = set(zip(done.get("kind", []), done.get("factor", []), done.get("level", []), done.get("seed", [])))
    cache, device = SeqCache(root), get_device("cpu")
    for kind in kinds:
        for factor, level, spec in experiment_list(cfg):
            for seed in cfg["seeds"]:
                if (kind, factor, level, seed) in seen:
                    continue
                _, res, _ = run_config(kind, spec, seed, cache.get(spec["lookback"]), device, cfg["sweep_budget"])
                row = {"factor": factor, "level": level, **res, "spec": json.dumps(spec)}
                pd.DataFrame([row]).to_csv(path, mode="a", header=not path.exists(), index=False)
                log(f"{kind} {factor}/{level} seed={seed} val_mse={res['val_mse']:.6e} ep={res['best_epoch']} t={res['train_seconds']}s")
    return pd.read_csv(path)


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    """Moyenne/écart-type par (kind, factor, level) + écart à la base (même kind)."""
    g = results.groupby(["kind", "factor", "level"], sort=False).agg(
        val_mse=("val_mse", "mean"), val_mse_std=("val_mse", "std"), val_mae=("val_mae", "mean"), val_r2=("val_r2", "mean"),
        val_da=("val_da", "mean"), gap=("gap_val_minus_train", "mean"), best_epoch=("best_epoch", "mean"),
        epochs=("epochs_run", "mean"), seconds=("train_seconds", "mean"), grad_mean=("grad_norm_mean", "mean"),
        grad_max=("grad_norm_max", "max"), n_seeds=("seed", "nunique"), spec=("spec", "first")).reset_index()
    base = g[g.factor == "base"].set_index("kind")["val_mse"]
    g["delta_vs_base"] = g["val_mse"] - g["kind"].map(base)
    return g


def combine_best(summary: pd.DataFrame, cfg: dict, kind: str) -> tuple[dict, list]:
    """Configuration combinée : pour chaque facteur, on retient le niveau de plus faible MSE Validation moyenne SI il bat la
    base de plus d'un écart-type inter-graines de la base ; sinon on garde la base. Les facteurs 'optimizer/regularization'
    qui fixent le même hyperparamètre sont résolus dans l'ordre du dictionnaire (les derniers retenus l'emportent)."""
    s = summarize_kind(summary, kind)
    base_row = s[s.factor == "base"].iloc[0]
    noise = float(base_row["val_mse_std"]) if np.isfinite(base_row["val_mse_std"]) else 0.0
    spec, chosen = copy.deepcopy(cfg["base"]), []
    for factor in cfg["factors"]:
        sub = s[s.factor == factor]
        best = sub.loc[sub["val_mse"].idxmin()]
        if base_row["val_mse"] - best["val_mse"] > noise:
            spec.update(cfg["factors"][factor][_key(cfg["factors"][factor], best["level"])])
            chosen.append((factor, best["level"], float(base_row["val_mse"] - best["val_mse"])))
    return spec, chosen


def summarize_kind(summary, kind):
    return summary[summary.kind == kind]


def _key(levels: dict, level: str):
    return next(k for k in levels if str(k) == str(level))


# ------------------------------ diagnostic des gradients (BPTT) ------------------------------
def bptt_gradient_profile(model: nn.Module, X: np.ndarray, y: np.ndarray, device, n: int = 256) -> np.ndarray:
    """Norme moyenne de ∂L/∂h_t pour chaque pas t = 1..T (loss MSE sommée sur n séquences).

    Le noyau récurrent fusionné de PyTorch fait circuler le gradient en interne : on ne peut pas lire ∂L/∂h_t sur ses
    sorties. On DÉROULE donc la récurrence avec LSTMCell/GRUCell portant les MÊMES poids (couche unique), on vérifie que le
    déroulé reproduit exactement la sortie du modèle, puis on lit le gradient de chaque état caché h_t (BPTT explicite).
    Montre si le gradient décroît (vanishing) ou croît (exploding) en remontant le temps depuis t = T.
    """
    if model.config["num_layers"] != 1:
        raise NotImplementedError("Diagnostic disponible pour num_layers = 1.")
    model.eval().to(device)
    r = model.rnn
    is_lstm = isinstance(r, nn.LSTM)
    cell = (nn.LSTMCell if is_lstm else nn.GRUCell)(r.input_size, r.hidden_size).to(device)
    with torch.no_grad():
        cell.weight_ih.copy_(r.weight_ih_l0); cell.weight_hh.copy_(r.weight_hh_l0)
        cell.bias_ih.copy_(r.bias_ih_l0); cell.bias_hh.copy_(r.bias_hh_l0)
    x = torch.as_tensor(X[:n], dtype=torch.float32, device=device)
    t = torch.as_tensor(y[:n], dtype=torch.float32, device=device).reshape(-1, 1)
    h = torch.zeros(len(x), r.hidden_size, device=device); c = torch.zeros_like(h)
    hs = []
    for step in range(x.shape[1]):
        h, c = cell(x[:, step], (h, c)) if is_lstm else (cell(x[:, step], h), c)
        h.retain_grad(); hs.append(h)
    with torch.no_grad():
        if not torch.allclose(torch.stack(hs, 1), r(x)[0], atol=1e-5):
            raise AssertionError("Le déroulé manuel ne reproduit pas la sortie du modèle.")
    pred = model.head(model.head_drop(model.norm(hs[-1])))
    nn.functional.mse_loss(pred, t, reduction="sum").backward()
    prof = torch.stack([hh.grad.norm(dim=-1).mean() for hh in hs]).detach().cpu().numpy()
    model.zero_grad()
    return prof  # (T,)
