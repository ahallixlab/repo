"""Modèle LSTM (Long Short-Term Memory) : 3 portes (oubli, entrée, sortie) + cellule mémoire c_t séparée de h_t."""
from torch import nn

from .base import RecurrentRegressor


class LSTMRegressor(RecurrentRegressor):
    rnn_cls = nn.LSTM
    kind = "lstm"
