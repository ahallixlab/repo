"""Modèle GRU (Gated Recurrent Unit) : 2 portes (mise à jour, reset), pas de cellule mémoire séparée -> moins de paramètres."""
from torch import nn

from .base import RecurrentRegressor


class GRURegressor(RecurrentRegressor):
    rnn_cls = nn.GRU
    kind = "gru"
