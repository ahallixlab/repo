"""Interface commune des régresseurs récurrents (LSTM / GRU) : (batch, lookback, n_features) -> (batch, 1)."""
from __future__ import annotations

import warnings

import torch
from torch import nn


class RecurrentRegressor(nn.Module):
    """Couche récurrente (LSTM ou GRU) -> dernier pas de temps -> Linear -> rendement prédit (scalaire).

    Le dernier pas de temps (t = decision_date) résume toute la fenêtre grâce à l'état caché h_t.
    """
    rnn_cls: type[nn.Module]
    kind = "base"

    def __init__(self, n_features: int, hidden_size: int = 32, num_layers: int = 1, dropout: float = 0.0,
                 norm: str | None = None, head_dropout: float = 0.0):
        super().__init__()
        if n_features < 1 or hidden_size < 1 or num_layers < 1 or not 0.0 <= dropout < 1.0:
            raise ValueError("Paramètres invalides (n_features, hidden_size, num_layers >= 1 ; 0 <= dropout < 1).")
        if num_layers == 1 and dropout > 0:
            # Le dropout interne de PyTorch s'applique ENTRE couches : sans effet avec une seule couche.
            warnings.warn("dropout ignoré : num_layers=1 (dropout interne PyTorch entre couches uniquement).")
        if norm not in (None, "batch", "layer") or not 0.0 <= head_dropout < 1.0:
            raise ValueError("norm doit être None, 'batch' ou 'layer' ; 0 <= head_dropout < 1.")
        self.config = {"n_features": n_features, "hidden_size": hidden_size, "num_layers": num_layers, "dropout": dropout}
        if norm is not None:
            self.config["norm"] = norm
        if head_dropout:
            self.config["head_dropout"] = head_dropout
        self.rnn = self.rnn_cls(input_size=n_features, hidden_size=hidden_size, num_layers=num_layers,
                                dropout=dropout if num_layers > 1 else 0.0, batch_first=True)
        # Normalisation optionnelle appliquée à l'état caché final h_T (jamais à l'intérieur de la récurrence) :
        # BatchNorm1d normalise sur le batch ; LayerNorm sur les unités de chaque séquence (indépendant de la taille de batch).
        self.norm = {None: nn.Identity(), "batch": nn.BatchNorm1d(hidden_size), "layer": nn.LayerNorm(hidden_size)}[norm]
        self.head_drop = nn.Dropout(head_dropout)  # dropout efficace même avec num_layers=1
        self.head = nn.Linear(hidden_size, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.forward_with_states(x)[0]

    def forward_with_states(self, x: torch.Tensor):
        """Retourne (prédiction (batch,1), états cachés (batch, lookback, hidden)) : sert au diagnostic des gradients BPTT."""
        if x.ndim != 3 or x.shape[-1] != self.config["n_features"]:
            raise ValueError(f"Entrée attendue (batch, lookback, {self.config['n_features']}), reçu {tuple(x.shape)}.")
        out, _ = self.rnn(x)          # out : (batch, lookback, hidden_size) ; état final ignoré (déjà dans out[:, -1])
        return self.head(self.head_drop(self.norm(out[:, -1, :]))), out

    def count_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)
